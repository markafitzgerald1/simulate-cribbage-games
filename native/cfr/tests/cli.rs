//! The command-line binary: argument errors, and every subcommand run end to
//! end on output folders small enough for a test. The commands' results are
//! compared with the library functions they wrap, so these tests check the
//! wiring (paths, parsing, exit codes), not the arithmetic.

mod common;

use cfr_inputs::driver::{self, CheckedTrees, Outcome};
use cfr_inputs::game::canonical;
use cfr_inputs::left_on_table::left_on_table;
use cfr_inputs::menus::{self, FILES, NIL};
use cfr_inputs::solve::{Solver, Trees, certificate};
use cfr_inputs::support::{Pair, support};
use cfr_inputs::trees::{Menus, Tree, offsets_bytes};
use cfr_inputs::values::play_values;
use common::{Small, SmallTrees, small, two_policies};
use std::fs::OpenOptions;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant};

fn cli(args: &[&str]) -> Output {
    Command::new(env!("CARGO_BIN_EXE_cfr-inputs"))
        .args(args)
        .output()
        .unwrap()
}

fn scratch(name: &str) -> PathBuf {
    let dir = PathBuf::from(env!("CARGO_TARGET_TMPDIR")).join(format!("cli-{name}"));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).unwrap();
    dir
}

fn text(bytes: &[u8]) -> String {
    String::from_utf8_lossy(bytes).into_owned()
}

/// A tree file for a Pone hand with no deals: every root absent.
fn no_trees() -> Tree {
    Tree {
        roots: vec![NIL; 1820],
        nodes: Vec::new(),
        edges: Vec::new(),
    }
}

/// `digests` prints the menu and tree folder digests and those of the named
/// single-file outputs, in the binary's order.
fn assert_digests(dir: &Path, files: &[&str]) {
    let (stdout, _) = expect(&["digests", "--output", dir.to_str().unwrap()], 0);
    let menus = driver::folder_sha256(&dir.join("menus"), FILES).unwrap();
    let trees = driver::folder_sha256(&dir.join("trees"), 1820).unwrap();
    let mut fields = vec![
        format!("\"menus\":\"{menus}\""),
        format!("\"trees\":\"{trees}\""),
    ];
    for name in files {
        let bytes = std::fs::read(dir.join(format!("{name}.bin"))).unwrap();
        fields.push(format!("\"{name}\":\"{}\"", driver::sha256(&bytes)));
    }
    let expected = format!("{{{}}}", fields.join(","));
    assert_eq!(stdout.lines().next().unwrap(), expected);
}

/// Run the binary and check its exit code; returns stdout and stderr.
fn expect(args: &[&str], code: i32) -> (String, String) {
    let out = cli(args);
    let (stdout, stderr) = (text(&out.stdout), text(&out.stderr));
    assert_eq!(out.status.code(), Some(code), "{args:?}: {stdout}{stderr}");
    (stdout, stderr)
}

#[test]
fn bad_arguments_exit_with_usage_errors() {
    for (args, message) in [
        (&[][..], "usage"),
        (&["menus"][..], "usage"),
        (&["menus", "--output"][..], "--output needs a value"),
        (&["menus", "--colour", "x"][..], "unknown option --colour"),
        (
            &["menus", "--threads", "x"][..],
            "--threads must be a number",
        ),
        (
            &["solve", "--pause-after-seconds", "x"][..],
            "--pause-after-seconds",
        ),
        (&["solve", "--max-iterations", "x"][..], "--max-iterations"),
        (&["menus", "--range", "5"][..], "--range must be START..END"),
        (
            &["menus", "--range", "a..5"][..],
            "--range must be START..END",
        ),
        (
            &["offsets", "--output", "x", "--range", "0..1"][..],
            "--range applies only to menus and trees",
        ),
    ] {
        let (_, stderr) = expect(args, 2);
        assert!(stderr.contains(message), "{args:?}: {stderr}");
    }
}

/// Write two priors no command may accept: one with no weight, and one on
/// Pone and Dealer both holding four aces (hand 0 each).
fn bad_priors(dir: &Path) -> (PathBuf, PathBuf) {
    (
        one_deal_prior(dir, "empty-prior.bin", 0, 0),
        one_deal_prior(dir, "impossible-prior.bin", 0, 1),
    )
}

/// Write a prior with all its weight on Pone holding four Aces (hand 0) and
/// Dealer holding `dealer_hand`.
fn one_deal_prior(dir: &Path, name: &str, dealer_hand: usize, weight: u64) -> PathBuf {
    let mut weights = vec![0u8; 1820 * 1820 * 8];
    weights[dealer_hand * 8..][..8].copy_from_slice(&weight.to_le_bytes());
    let path = dir.join(name);
    std::fs::write(&path, weights).unwrap();
    path
}

/// 2^59 on four Aces against four Kings (hands 0 and 1819), a deal that can
/// happen, is over the certificate's mass limit of about 2^58.
fn heavy_prior(dir: &Path) -> PathBuf {
    one_deal_prior(dir, "heavy-prior.bin", 1819, 1 << 59)
}

/// `support` refuses the priors both commands refuse (no weight, an
/// impossible deal; the mass limit is not its), and caps the pairs
/// before reading any file.
#[test]
fn support_refuses_bad_priors_and_too_many_pairs() {
    let dir = scratch("support-refusals");
    let out = dir.to_str().unwrap();
    let (empty_prior, impossible_prior) = bad_priors(&dir);
    let (empty_prior, impossible_prior) = (
        empty_prior.to_str().unwrap(),
        impossible_prior.to_str().unwrap(),
    );
    let word_policy = dir.join("word-policy.bin");
    std::fs::write(&word_policy, [0u8; 2]).unwrap();
    let word_policy = word_policy.to_str().unwrap();
    // The pair cap is checked before any file is read.
    let mut nine_pairs = vec!["support", "--output", out];
    for _ in 0..9 {
        nine_pairs.extend(["--policy", "missing.bin", "--prior", "missing.bin"]);
    }
    for (args, message) in [
        (
            vec![
                "support",
                "--output",
                out,
                "--policy",
                word_policy,
                "--prior",
                empty_prior,
            ],
            "prior has no weight",
        ),
        (
            vec![
                "support",
                "--output",
                out,
                "--policy",
                word_policy,
                "--prior",
                impossible_prior,
            ],
            "prior weights an impossible deal: Pone hand 0, Dealer hand 0",
        ),
        (nine_pairs, "at most eight --policy and --prior pairs"),
    ] {
        let (_, stderr) = expect(&args, 1);
        assert!(stderr.contains(message), "{args:?}: {stderr}");
    }
}

#[test]
fn failing_commands_exit_with_one() {
    let dir = scratch("failing");
    let out = dir.to_str().unwrap();
    let small_prior = dir.join("small-prior.bin");
    std::fs::write(&small_prior, [0u8; 8]).unwrap();
    let full_prior = dir.join("full-prior.bin");
    std::fs::write(&full_prior, vec![u8::MAX; 1820 * 1820 * 8]).unwrap();
    let odd_policy = dir.join("odd-policy.bin");
    std::fs::write(&odd_policy, [0u8; 3]).unwrap();
    let (empty_prior, impossible_prior) = bad_priors(&dir);
    let heavy_prior = heavy_prior(&dir);
    // The same weight on four Aces against four Aces, which cannot be dealt.
    let heavy_impossible = one_deal_prior(&dir, "heavy-impossible-prior.bin", 0, 1 << 59);
    let heavy_impossible = heavy_impossible.to_str().unwrap();
    let (small_prior, full_prior, odd_policy) = (
        small_prior.to_str().unwrap(),
        full_prior.to_str().unwrap(),
        odd_policy.to_str().unwrap(),
    );
    let empty_prior = empty_prior.to_str().unwrap();
    let impossible_prior = impossible_prior.to_str().unwrap();
    let heavy_prior = heavy_prior.to_str().unwrap();
    for (args, message) in [
        (vec!["unknown", "--output", out], "unknown command unknown"),
        (
            vec!["menus", "--output", out, "--range", "3..2"],
            "--range must lie within 0..3640",
        ),
        (
            vec!["trees", "--output", out, "--range", "0..1821"],
            "--range must lie within 0..1820",
        ),
        (vec!["trees", "--output", out], "No such file"),
        (
            vec!["solve", "--output", out],
            "solve needs exactly one --prior",
        ),
        (
            vec!["solve", "--output", out, "--prior", small_prior],
            "prior must be 1820 x 1820",
        ),
        (
            vec!["solve", "--output", out, "--prior", full_prior],
            "prior mass overflows",
        ),
        (
            vec!["solve", "--output", out, "--prior", empty_prior],
            "prior has no weight",
        ),
        (
            vec!["solve", "--output", out, "--prior", impossible_prior],
            "prior weights an impossible deal: Pone hand 0, Dealer hand 0",
        ),
        (
            vec!["solve", "--output", out, "--prior", heavy_prior],
            "exceeds the certificate's limit",
        ),
        // Over the limit and impossible: the limit is reported first.
        (
            vec!["solve", "--output", out, "--prior", heavy_impossible],
            "exceeds the certificate's limit",
        ),
        (
            vec!["support", "--output", out, "--policy", odd_policy],
            "matching --policy and --prior",
        ),
        (
            vec![
                "support", "--output", out, "--policy", odd_policy, "--prior", full_prior,
            ],
            "policy must be little-endian u16",
        ),
    ] {
        let (_, stderr) = expect(&args, 1);
        assert!(stderr.contains(message), "{args:?}: {stderr}");
    }
}

/// Write the small game's menus and trees as the binary lays them out: every
/// menu file (empty outside the small game) and every tree file (no roots
/// outside its two Pone hands). Returns the prior's path.
fn small_output(small_game: &Small, dir: &Path) -> PathBuf {
    let hands = canonical();
    std::fs::create_dir_all(dir.join("menus")).unwrap();
    std::fs::create_dir_all(dir.join("trees")).unwrap();
    let pones: Vec<usize> = small_game.trees.keys().copied().collect();
    let mut dealers = Vec::new();
    for pone_hand in &pones {
        dealers.extend(
            (0..1820).filter(|&dealer_hand| small_game.chance[pone_hand * 1820 + dealer_hand] != 0),
        );
    }
    for file_index in 0..FILES {
        let wanted = pones.contains(&file_index)
            || (file_index >= 1820 && dealers.contains(&(file_index - 1820)));
        let bytes = if wanted {
            menus::build(file_index, &hands)
        } else {
            Vec::new()
        };
        std::fs::write(dir.join("menus").join(format!("{file_index}.bin")), bytes).unwrap();
    }
    let none = no_trees();
    for pone_hand in 0..1820 {
        let bytes = small_game.trees.get(&pone_hand).unwrap_or(&none).to_bytes();
        std::fs::write(dir.join("trees").join(format!("{pone_hand}.bin")), bytes).unwrap();
    }
    let prior = dir.join("prior.bin");
    let bytes: Vec<u8> = small_game
        .chance
        .iter()
        .flat_map(|chance_weight| chance_weight.to_le_bytes())
        .collect();
    std::fs::write(&prior, bytes).unwrap();
    prior
}

/// The small game written to a fresh folder: the game, the folder and the
/// prior's path.
fn small_folder(name: &str) -> (Small, PathBuf, String) {
    let small_game = small();
    let dir = scratch(name);
    let prior = small_output(&small_game, &dir).to_str().unwrap().to_owned();
    (small_game, dir, prior)
}

/// The even split at every decision, and the file it is written to.
fn uniform_policy(small_game: &Small, dir: &Path) -> (Vec<u16>, String) {
    let game = small_game.game();
    let actions = usize::try_from(small_game.menus.actions).unwrap();
    let uniform = Solver::new(&game, vec![0.0; actions], vec![0.0; actions]).rounded(&game);
    let path = dir.join("uniform-policy.bin");
    let bytes: Vec<u8> = uniform
        .iter()
        .flat_map(|units| units.to_le_bytes())
        .collect();
    std::fs::write(&path, bytes).unwrap();
    (uniform, path.to_str().unwrap().to_owned())
}

/// `values` writes the library's costs, and a record that names every input's
/// digest and the certificate's exact numbers.
#[test]
fn values_writes_the_costs_and_binds_their_inputs() {
    let (small_game, dir, prior) = small_folder("values");
    let (policy, policy_path) = uniform_policy(&small_game, &dir);
    let out = dir.to_str().unwrap();
    let (_, stderr) = expect(&["values", "--output", out, "--prior", &prior], 1);
    assert!(
        stderr.contains("exactly one --policy and one --prior"),
        "{stderr}"
    );
    let args = [
        "values",
        "--output",
        out,
        "--policy",
        &policy_path,
        "--prior",
        &prior,
    ];
    expect(&args, 0);

    let game = small_game.game();
    let trees = SmallTrees(&small_game.trees);
    let costs = std::fs::read(dir.join("values.bin")).unwrap();
    let read: Vec<u16> = costs
        .as_chunks()
        .0
        .iter()
        .map(|[low, high]| u16::from(*low) + 256 * u16::from(*high))
        .collect();
    assert_eq!(read, play_values(&game, &trees, &policy).costs);
    assert_eq!(costs.len(), 2 * read.len());
    let exact = certificate(&game, &trees, &policy);
    let file = |path: &Path| driver::sha256(&std::fs::read(path).unwrap());
    let digests = [
        (
            "menus",
            driver::folder_sha256(&dir.join("menus"), FILES).unwrap(),
        ),
        (
            "trees",
            driver::folder_sha256(&dir.join("trees"), 1820).unwrap(),
        ),
        ("offsets", driver::sha256(&offsets_bytes(&small_game.menus))),
        ("prior", file(Path::new(&prior))),
        ("policy", file(Path::new(&policy_path))),
        ("values", driver::sha256(&costs)),
    ]
    .map(|(name, digest)| format!("\"{name}_sha256\":\"{digest}\""));
    let expected = format!(
        "{{{},\"pone_best_response\":{},\"dealer_best_response\":{},\"denominator\":{},\"exposure\":{}}}\n",
        digests.join(","),
        exact.upper,
        -exact.lower,
        exact.denominator,
        exact.exposure()
    );
    let record = std::fs::read_to_string(dir.join("values.json")).unwrap();
    assert_eq!(record, expected);
}

/// `left-on-table` reports the library's numbers, for both seats together and
/// apart, and names every input's digest.
#[test]
fn left_on_table_reports_the_measure_and_binds_its_inputs() {
    let (small_game, dir, prior) = small_folder("left-on-table");
    let (uniform, uniform_path) = uniform_policy(&small_game, &dir);
    let game = small_game.game();
    let trees = SmallTrees(&small_game.trees);
    // The baseline has to leave plays unmade, so it is a solved policy.
    let (baseline, _) = two_policies(&small_game);
    let baseline_path = dir.join("baseline-policy.bin");
    std::fs::write(&baseline_path, driver::u16_bytes(&baseline)).unwrap();
    let out = dir.to_str().unwrap();
    let (command, path) = ("left-on-table", baseline_path.to_str().unwrap());
    let one = [
        command, "--output", out, "--prior", &prior, "--policy", path,
    ];
    let (_, stderr) = expect(&one, 1);
    assert!(stderr.contains("a baseline and a judged"), "{stderr}");
    let (stdout, _) = expect(&[&one[..], &["--policy", &uniform_path]].concat(), 0);

    let record = std::fs::read_to_string(dir.join("left-on-table.json")).unwrap();
    assert_eq!(stdout.lines().next(), record.lines().next());
    let [pone, dealer] = left_on_table(&game, &trees, &baseline, &uniform);
    let both = pone + dealer;
    assert!(both.lost > 0.0);
    let file = |path: &Path| driver::sha256(&std::fs::read(path).unwrap());
    let mut fields = vec![
        format!("\"baseline_sha256\":\"{}\"", file(&baseline_path)),
        format!("\"judged_sha256\":\"{}\"", file(Path::new(&uniform_path))),
        format!("\"prior_sha256\":\"{}\"", file(Path::new(&prior))),
        format!("\"per_visit\":{},", both.per_visit()),
        format!(
            "\"per_visit_at_baseline\":{},",
            (pone.lost_at_baseline + dealer.lost_at_baseline)
                / (pone.visits_at_baseline + dealer.visits_at_baseline)
        ),
        format!(
            "\"menus_sha256\":\"{}\"",
            driver::folder_sha256(&dir.join("menus"), FILES).unwrap()
        ),
        format!(
            "\"trees_sha256\":\"{}\"",
            driver::folder_sha256(&dir.join("trees"), 1820).unwrap()
        ),
        format!("\"points_per_deal\":{},", both.lost / 2.0),
    ];
    for (name, seat) in [("pone", pone), ("dealer", dealer)] {
        fields.push(format!(
            "\"{name}\":{{\"positions\":{},\"visits_per_deal\":{},\"per_visit\":{},\"per_visit_at_baseline\":{}}}",
            seat.positions,
            seat.visits,
            seat.per_visit(),
            seat.per_visit_at_baseline()
        ));
    }
    for field in fields {
        assert!(record.contains(&field), "{field} not in {record}");
    }
}

/// One of the small game's Pone hands, with its tree's file and its bytes.
fn one_tree(small_game: &Small, dir: &Path) -> (usize, PathBuf, Vec<u8>) {
    let pone_hand = *small_game.trees.keys().next().unwrap();
    let path = dir.join("trees").join(format!("{pone_hand}.bin"));
    let bytes = std::fs::read(&path).unwrap();
    (pone_hand, path, bytes)
}

fn assert_no_values(dir: &Path) {
    for file in ["values.json", "values.bin"] {
        assert!(!dir.join(file).exists(), "{file} was written");
    }
}

/// The digests name the bytes that were used: the menus' come from the bytes
/// loaded, and a tree that differs when read, even once, stops the work.
#[test]
fn a_tree_changed_after_its_digest_is_never_used() {
    let (small_game, dir, _) = small_folder("changed-inputs");
    let (menus, menus_digest) = driver::load_menus(&dir).unwrap();
    assert_eq!(menus.history, small_game.menus.history);
    let folder = |name, count| driver::folder_sha256(&dir.join(name), count).unwrap();
    assert_eq!(menus_digest, folder("menus", FILES));
    let trees = CheckedTrees::open(&dir).unwrap();
    assert_eq!(trees.sha256(), folder("trees", 1820));

    // Another valid tree for the hand, put back after a single read.
    let (pone_hand, path, original) = one_tree(&small_game, &dir);
    assert_eq!(trees.tree(pone_hand).to_bytes(), original);
    std::fs::write(&path, no_trees().to_bytes()).unwrap();
    let read = std::panic::catch_unwind(|| trees.tree(pone_hand).to_bytes());
    let message = *read.unwrap_err().downcast::<String>().unwrap();
    assert!(message.contains("changed while it was in use"), "{message}");
    std::fs::write(&path, &original).unwrap();
    assert_eq!(trees.tree(pone_hand).to_bytes(), original);
}

/// Put a new named pipe at `path`, replacing what is there in one step.
fn place_pipe(path: &Path) {
    let new = path.with_extension("new");
    let made = Command::new("mkfifo").arg(&new).status().unwrap();
    assert!(made.success());
    std::fs::rename(new, path).unwrap();
}

/// Run `values` with one tree's file a named pipe, which gives its first
/// `right_reads` readers `right` and every later one another valid tree.
/// Returns whether it succeeded, its stderr and how often it read the tree.
fn values_with_piped_tree(
    args: &[&str],
    path: &Path,
    right: &[u8],
    right_reads: usize,
) -> (bool, String, usize) {
    place_pipe(path);
    let mut child = Command::new(env!("CARGO_BIN_EXE_cfr-inputs"))
        .args(args)
        .stdout(Stdio::null())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    let stopped = AtomicBool::new(false);
    let wrong = no_trees().to_bytes();
    std::thread::scope(|scope| {
        let writer = scope.spawn(|| {
            let mut reads = 0;
            loop {
                // Opening waits for a reader. The next reader then finds a new
                // pipe, so no reader ever gets two trees.
                let mut pipe = OpenOptions::new().write(true).open(path).unwrap();
                if stopped.load(Ordering::SeqCst) {
                    return reads;
                }
                place_pipe(path);
                let bytes = if reads < right_reads { right } else { &wrong };
                // It fails if the command stopped in the middle of a read.
                let _ = pipe.write_all(bytes);
                reads += 1;
            }
        });
        let deadline = Instant::now() + Duration::from_secs(60);
        while child.try_wait().unwrap().is_none() {
            if Instant::now() > deadline {
                child.kill().unwrap();
            }
            std::thread::sleep(Duration::from_millis(10));
        }
        let output = child.wait_with_output().unwrap();
        stopped.store(true, Ordering::SeqCst);
        // Release the writer, which waits for a reader.
        while !writer.is_finished() {
            drop(OpenOptions::new().read(true).write(true).open(path));
            std::thread::sleep(Duration::from_millis(10));
        }
        (
            output.status.success(),
            text(&output.stderr),
            writer.join().unwrap(),
        )
    })
}

/// The command itself checks every read: it stops if the tree changes right
/// after its digest, in the certificate, or at the last read, in the values.
#[test]
fn values_stops_if_a_tree_changes_after_its_digest() {
    let (small_game, dir, prior) = small_folder("values-changed-tree");
    let (_, policy) = uniform_policy(&small_game, &dir);
    let (_, path, right) = one_tree(&small_game, &dir);
    let out = dir.to_str().unwrap();
    let args = [
        "values", "--output", out, "--policy", &policy, "--prior", &prior,
    ];
    let run = |right_reads| values_with_piped_tree(&args, &path, &right, right_reads);
    let (succeeded, stderr, reads) = run(usize::MAX);
    assert!(succeeded && reads > 2, "{reads} reads: {stderr}");
    for file in ["values.json", "values.bin"] {
        std::fs::remove_file(dir.join(file)).unwrap();
    }
    for right_reads in [1, reads - 1] {
        let (succeeded, stderr, _) = run(right_reads);
        assert!(!succeeded, "wrong after {right_reads} of {reads} reads");
        assert!(stderr.contains("changed while it was in use"), "{stderr}");
        assert_no_values(&dir);
    }
}

/// `values` refuses what the certificate cannot carry and a policy that is not
/// one for the menus, before it writes anything.
#[test]
fn values_refuses_a_bad_prior_or_policy() {
    let (small_game, dir, prior) = small_folder("values-refusals");
    let (mut policy, policy_path) = uniform_policy(&small_game, &dir);
    let heavy_prior = heavy_prior(&dir);
    policy[0] += 1;
    let bytes: Vec<u8> = policy
        .iter()
        .flat_map(|units| units.to_le_bytes())
        .collect();
    let uneven_policy = dir.join("uneven-policy.bin");
    std::fs::write(&uneven_policy, bytes).unwrap();
    let (heavy_prior, uneven_policy) = (
        heavy_prior.to_str().unwrap(),
        uneven_policy.to_str().unwrap(),
    );
    for (policy, prior, message) in [
        (
            policy_path.as_str(),
            heavy_prior,
            "exceeds the certificate's limit",
        ),
        (
            uneven_policy,
            prior.as_str(),
            "policy menu 0 holds 1001 units",
        ),
    ] {
        let out = dir.to_str().unwrap();
        let args = [
            "values", "--output", out, "--policy", policy, "--prior", prior,
        ];
        let (_, stderr) = expect(&args, 1);
        assert!(stderr.contains(message), "{stderr}");
        assert_no_values(&dir);
    }
}

/// `support` reports a missing tree file, or a directory in its place, as an
/// I/O error with exit status 1.
#[test]
fn support_reports_a_missing_tree_file() {
    let (small_game, dir, prior) = small_folder("no-tree");
    let (_, policy) = uniform_policy(&small_game, &dir);
    let args = [
        "support",
        "--output",
        dir.to_str().unwrap(),
        "--policy",
        &policy,
        "--prior",
        &prior,
    ];
    let missing = dir.join("trees").join("1819.bin");
    std::fs::remove_file(&missing).unwrap();
    let (_, stderr) = expect(&args, 1);
    assert!(stderr.contains("No such file"), "{stderr}");
    // A directory where a tree file belongs is refused the same way.
    std::fs::create_dir(&missing).unwrap();
    let (_, stderr) = expect(&args, 1);
    assert!(stderr.contains("is not a file"), "{stderr}");
}

#[test]
#[ignore = "slow (13-45 s), not broken: CI always runs it; locally run cargo test --release -- --include-ignored"]
fn solve_support_and_digests_run_on_a_small_output() {
    let (small_game, dir, prior) = small_folder("small");
    let (out, prior) = (dir.to_str().unwrap(), prior.as_str());

    let (stdout, _) = expect(
        &["solve", "--output", out, "--prior", prior, "--threads", "2"],
        0,
    );
    assert_eq!(stdout.trim(), "Converged(128)");
    // The same solve run in process, from the same prior, writes the same policy.
    let reference = scratch("small-reference");
    let game = small_game.game();
    let outcome = driver::run(
        &reference,
        &game,
        &SmallTrees(&small_game.trees),
        "x",
        None,
        4096,
    )
    .unwrap();
    assert_eq!(outcome, Outcome::Converged(128));
    let policy = std::fs::read(dir.join("policy.bin")).unwrap();
    assert_eq!(policy, std::fs::read(reference.join("policy.bin")).unwrap());
    // A zero budget pauses after one iteration, and a cap stops at it.
    let (_, held, held_prior) = small_folder("paused");
    let (out_held, prior_held) = (held.to_str().unwrap(), held_prior.as_str());
    let (stdout, _) = expect(
        &[
            "solve",
            "--output",
            out_held,
            "--prior",
            prior_held,
            "--pause-after-seconds",
            "0",
        ],
        3,
    );
    assert_eq!(stdout.trim(), "Paused(1)");
    let (stdout, _) = expect(
        &[
            "solve",
            "--output",
            out_held,
            "--prior",
            prior_held,
            "--max-iterations",
            "2",
        ],
        4,
    );
    assert_eq!(stdout.trim(), "Capped(2)");
    // Running the converged solve again returns the recorded result.
    let (stdout, _) = expect(&["solve", "--output", out, "--prior", prior], 0);
    assert_eq!(stdout.trim(), "Converged(128)");

    let policy_path = dir.join("policy.bin");
    let policy_arg = policy_path.to_str().unwrap();
    expect(
        &[
            "support", "--output", out, "--policy", policy_arg, "--prior", prior,
        ],
        0,
    );
    let words: Vec<u16> = policy
        .as_chunks::<2>()
        .0
        .iter()
        .map(|&word| u16::from_le_bytes(word))
        .collect();
    let pair = Pair {
        policy: &words,
        prior: &small_game.chance,
    };
    let menus = Menus::load(&dir).unwrap();
    let flags = support(&menus, &SmallTrees(&small_game.trees), &[pair]);
    assert_eq!(std::fs::read(dir.join("support.bin")).unwrap(), flags);

    // A policy one action short, or with a menu not holding 1,000 units, is
    // refused rather than read as a rounded policy.
    let short = dir.join("short-policy.bin");
    std::fs::write(&short, &policy[..policy.len() - 2]).unwrap();
    let mut emptied = policy.clone();
    emptied[..2 * usize::from(menus.width[0])].fill(0);
    let emptied_path = dir.join("emptied-policy.bin");
    std::fs::write(&emptied_path, &emptied).unwrap();
    for (bad, message) in [
        (&short, "policy has"),
        (&emptied_path, "policy menu 0 holds 0 units, not 1000"),
    ] {
        let (_, stderr) = expect(
            &[
                "support",
                "--output",
                out,
                "--policy",
                bad.to_str().unwrap(),
                "--prior",
                prior,
            ],
            1,
        );
        assert!(stderr.contains(message), "{stderr}");
    }

    assert_digests(&dir, &["policy", "support"]);
}

#[test]
fn digests_of_an_empty_output_are_empty() {
    let dir = scratch("empty");
    let (stdout, _) = expect(&["digests", "--output", dir.to_str().unwrap()], 0);
    assert_eq!(stdout.lines().next().unwrap(), "{}");
}

#[test]
#[ignore = "slow (13-45 s), not broken: CI always runs it; locally run cargo test --release -- --include-ignored"]
fn menus_and_trees_write_the_files_in_their_range() {
    // Every Dealer menu, since a Pone hand's trees reach almost every Dealer
    // hand, plus one Pone menu and its trees.
    let dir = scratch("range");
    let out = dir.to_str().unwrap();
    let hands = canonical();
    let pone_hand = 77;
    // Four processes, because threads share one process's coverage counters.
    std::thread::scope(|scope| {
        for start in (1820..3640).step_by(455) {
            scope.spawn(move || {
                let range = format!("{start}..{}", start + 455);
                expect(&["menus", "--output", out, "--range", &range], 0);
            });
        }
    });
    let one = format!("{pone_hand}..{}", pone_hand + 1);
    expect(
        &["menus", "--output", out, "--range", &one, "--threads", "2"],
        0,
    );
    for file_index in 0..1820 {
        let path = dir.join("menus").join(format!("{file_index}.bin"));
        if file_index == pone_hand {
            assert_eq!(
                std::fs::read(&path).unwrap(),
                menus::build(file_index, &hands)
            );
        } else {
            assert!(!path.exists());
            std::fs::write(path, []).unwrap();
        }
    }
    let dealer = dir.join("menus").join("3000.bin");
    assert_eq!(std::fs::read(dealer).unwrap(), menus::build(3000, &hands));
    expect(&["trees", "--output", out, "--range", &one], 0);
    let menus = Menus::load(&dir).unwrap();
    let built = std::fs::read(dir.join("trees").join(format!("{pone_hand}.bin"))).unwrap();
    let tree = Tree::build(&menus, &hands, pone_hand);
    assert_eq!(built, tree.to_bytes());
    assert_eq!(Tree::read(&dir, pone_hand).unwrap().to_bytes(), built);
    assert!(
        !dir.join("trees")
            .join(format!("{}.bin", pone_hand + 1))
            .exists()
    );

    expect(&["offsets", "--output", out], 0);
    let offsets = std::fs::read(dir.join("offsets.bin")).unwrap();
    assert_eq!(offsets, offsets_bytes(&menus));
    // With every tree file present, `digests` covers all three outputs.
    let none = no_trees();
    for other_hand in (0..1820).filter(|&other_hand| other_hand != pone_hand) {
        std::fs::write(
            dir.join("trees").join(format!("{other_hand}.bin")),
            none.to_bytes(),
        )
        .unwrap();
    }
    assert_digests(&dir, &["offsets"]);
}
