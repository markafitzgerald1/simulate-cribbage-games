//! Resumable solve driver: iterate, checkpoint after every iteration, and
//! certify on a fixed schedule.
//!
//! Pausing never certifies: the certificate schedule depends only on the
//! iteration number (1, 8, 32 and every multiple of 128), so a resumed solve
//! ends on exactly the policy an uninterrupted one would. A driver that
//! certified whenever its time budget ran out, and stopped once that
//! certificate met the target, could end a paused run on a different
//! iteration, and so on a different policy.
//!
//! Layout under the output directory:
//! * `checkpoint-N/regret.bin`, `checkpoint-N/average.bin`: little-endian
//!   `f64` arrays after iteration `N`; only the newest generation is kept.
//! * `checkpoint.json`: the committed generation, the SHA-256 of both arrays
//!   and the input identity, checked before any resume.
//! * `policy-N.bin`, `certificate-N.json`: rounded policy (`u16` per action)
//!   and its exact certificate at each scheduled iteration. After a crash
//!   either may exist without the other; the resume certifies again and
//!   rewrites both identically.
//! * `policy.bin`, `solve.json`: the final policy once the target is met;
//!   `solve.json` is written last and marks the solve finished.

use super::solve::{Certificate, Game, POLICY_UNITS, Solver, Trees};
use super::trees::{Menus, Tree};
use rayon::prelude::*;
use sha2::{Digest, Sha256};
use std::io;
use std::path::Path;
use std::time::Instant;

/// Whether iteration `it` is certified.
pub fn scheduled(it: u32) -> bool {
    it == 1 || it == 8 || it == 32 || it.is_multiple_of(128)
}

pub fn sha256(bytes: &[u8]) -> String {
    use std::fmt::Write;
    Sha256::digest(bytes)
        .iter()
        .fold(String::new(), |mut hex, byte| {
            write!(hex, "{byte:02x}").expect("writing to a String");
            hex
        })
}

/// The SHA-256 hex digest of each of `dir/{0..count}.bin`, in file order.
fn file_digests(dir: &Path, count: usize) -> io::Result<Vec<String>> {
    (0..count)
        .into_par_iter()
        .map(|file_index| {
            let bytes = std::fs::read(dir.join(format!("{file_index}.bin")));
            bytes.map(|bytes| sha256(&bytes))
        })
        .collect()
}

/// SHA-256 of per-file hex digests, one per line in file order.
fn digest_of(digests: &[String]) -> String {
    let lines: Vec<String> = digests.iter().map(|digest| format!("{digest}\n")).collect();
    sha256(lines.concat().as_bytes())
}

/// SHA-256 of the per-file SHA-256 hex digests of `dir/{0..count}.bin`, one
/// per line in file order.
pub fn folder_sha256(dir: &Path, count: usize) -> io::Result<String> {
    Ok(digest_of(&file_digests(dir, count)?))
}

/// Load the menus with the folder digest of the very bytes they came from.
pub fn load_menus(dir: &Path) -> io::Result<(Menus, String)> {
    let files = Menus::read_files(dir)?;
    let digests: Vec<String> = files.par_iter().map(|bytes| sha256(bytes)).collect();
    Ok((Menus::from_files(&files), digest_of(&digests)))
}

/// Trees read from `dir/trees/{p}.bin` on demand, each checked every time.
/// A walk reads each tree many times, so a digest taken before or after it
/// could describe other bytes than some pass used.
pub struct CheckedTrees<'a> {
    dir: &'a Path,
    digests: Vec<String>,
}

impl CheckedTrees<'_> {
    /// Take the digests that every later read must match.
    pub fn open(dir: &Path) -> io::Result<CheckedTrees<'_>> {
        let digests = file_digests(&dir.join("trees"), 1820)?;
        Ok(CheckedTrees { dir, digests })
    }

    /// The folder digest of the only bytes this source will return.
    pub fn sha256(&self) -> String {
        digest_of(&self.digests)
    }
}

impl Trees for CheckedTrees<'_> {
    fn tree(&self, pone_hand: usize) -> Tree {
        let bytes = Tree::read_bytes(self.dir, pone_hand).expect("Tree read");
        assert_eq!(
            sha256(&bytes),
            self.digests[pone_hand],
            "tree {pone_hand} changed while it was in use"
        );
        Tree::from_bytes(&bytes)
    }
}

fn f64_bytes(values: &[f64]) -> Vec<u8> {
    values
        .iter()
        .flat_map(|value| value.to_le_bytes())
        .collect()
}

/// The little-endian bytes of `values`, in order.
pub fn u16_bytes(values: &[u16]) -> Vec<u8> {
    values
        .iter()
        .flat_map(|value| value.to_le_bytes())
        .collect()
}

fn f64s(bytes: &[u8]) -> Vec<f64> {
    let (chunks, rest) = bytes.as_chunks::<8>();
    assert!(rest.is_empty(), "f64 array length");
    chunks
        .iter()
        .map(|&chunk| f64::from_le_bytes(chunk))
        .collect()
}

/// Write to a temporary name, flush it to disk, then rename over `path`, so a
/// crash leaves either the old file or the complete new one. The rename itself
/// is durable only once the parent directory is synced, which the solve loop
/// does before deleting the previous checkpoint generation.
pub fn write_atomic(path: &Path, bytes: &[u8]) -> io::Result<()> {
    use std::io::Write;
    let mut tmp = path.as_os_str().to_owned();
    tmp.push(".tmp");
    let mut file = std::fs::File::create(&tmp)?;
    file.write_all(bytes)?;
    file.sync_all()?;
    drop(file);
    std::fs::rename(&tmp, path)
}

/// Read one field of the flat JSON objects this module writes. A quoted value
/// runs to the next quote (values never contain quotes or escapes); a bare
/// value runs to the next comma or closing brace.
fn field<'a>(json: &'a str, name: &str) -> Option<&'a str> {
    let key = format!("\"{name}\":");
    let rest = json[json.find(&key)? + key.len()..].trim_start();
    if let Some(quoted) = rest.strip_prefix('"') {
        return Some(&quoted[..quoted.find('"')?]);
    }
    Some(rest[..rest.find([',', '}'])?].trim())
}

/// The solver's arithmetic version. Raise it whenever a change alters what
/// an iteration adds to the saved regrets or averages, so that a checkpoint
/// saved by older code is refused instead of mixed with newer iterations.
/// Version 2 averages Dealer's strategy from before its update. Version 3
/// plays every action with at least `solve::MIN_PROBABILITY`.
pub const SOLVER_VERSION: u32 = 3;

/// The input identity a checkpoint is bound to: the prior's SHA-256 and the
/// menu and tree folder digests. [`run`] adds the solver version to it.
pub fn identity(prior_sha256: &str, menus: &str, trees: &str) -> String {
    format!("prior:{prior_sha256},menus:{menus},trees:{trees}")
}

/// Flush a directory's entries (new names, renames, removals) to disk.
fn sync_dir(dir: &Path) -> io::Result<()> {
    std::fs::File::open(dir)?.sync_all()
}

/// How a call to [`run`] ended.
#[derive(Debug, PartialEq, Eq)]
pub enum Outcome {
    /// The exposure target was met at this iteration.
    Converged(u32),
    /// The time budget ran out after this committed iteration.
    Paused(u32),
    /// The iteration cap was reached without meeting the target.
    Capped(u32),
}

fn certificate_json(it: u32, certificate: &Certificate, seconds: f64) -> String {
    let units_cubed = i128::from(POLICY_UNITS).pow(3);
    format!(
        "{{\"iteration\":{it},\"joint_num\":\"{}\",\"joint_den\":\"{}\",\"upper_num\":\"{}\",\"lower_num\":\"{}\",\"br_den\":\"{}\",\"exposure\":{},\"seconds\":{seconds:.3}}}\n",
        certificate.joint,
        certificate.denominator * units_cubed,
        certificate.upper,
        certificate.lower,
        certificate.denominator,
        certificate.exposure()
    )
}

/// Certify iteration `it`: write its rounded policy and certificate, and on
/// meeting the target also `policy.bin` and `solve.json`, the latter last.
fn certify(
    dir: &Path,
    game: &Game,
    trees: &dyn Trees,
    solver: &Solver,
    it: u32,
    identity: &str,
) -> io::Result<bool> {
    let began = Instant::now();
    let policy = solver.rounded(game);
    let bytes = u16_bytes(&policy);
    write_atomic(&dir.join(format!("policy-{it}.bin")), &bytes)?;
    let certificate = super::solve::certificate(game, trees, &policy);
    let json = certificate_json(it, &certificate, began.elapsed().as_secs_f64());
    write_atomic(&dir.join(format!("certificate-{it}.json")), json.as_bytes())?;
    if !certificate.converged() {
        return Ok(false);
    }
    write_atomic(&dir.join("policy.bin"), &bytes)?;
    // `policy.bin` is on disk before `solve.json`, which vouches for it.
    sync_dir(dir)?;
    let finished = format!(
        "{{\"iteration\":{it},\"policy_sha256\":\"{}\",\"identity\":\"{identity}\",\"exposure\":{}}}\n",
        sha256(&bytes),
        certificate.exposure()
    );
    write_atomic(&dir.join("solve.json"), finished.as_bytes())?;
    Ok(true)
}

/// The recorded result of a finished solve, after checking it was made from
/// these inputs and that `policy.bin` is the policy it recorded.
fn finished(dir: &Path, identity: &str) -> io::Result<Option<u32>> {
    let path = dir.join("solve.json");
    if !path.exists() {
        return Ok(None);
    }
    let json = std::fs::read_to_string(&path)?;
    let get = |field_name: &str| {
        field(&json, field_name)
            .map(str::to_owned)
            .ok_or_else(|| io::Error::other(format!("solve.json lacks {field_name}")))
    };
    if get("identity")? != identity {
        return Err(io::Error::other(
            "solve.json was made from different inputs",
        ));
    }
    if sha256(&std::fs::read(dir.join("policy.bin"))?) != get("policy_sha256")? {
        return Err(io::Error::other("policy.bin does not match solve.json"));
    }
    Ok(Some(get("iteration")?.parse().map_err(io::Error::other)?))
}

/// The committed checkpoint's iteration and arrays, after checking its input
/// identity and array digests, or iteration zero with zeroed arrays.
fn resume(
    dir: &Path,
    identity: &str,
    action_count: usize,
) -> io::Result<(u32, Vec<f64>, Vec<f64>)> {
    let manifest = dir.join("checkpoint.json");
    if !manifest.exists() {
        return Ok((0, vec![0.0; action_count], vec![0.0; action_count]));
    }
    let json = std::fs::read_to_string(&manifest)?;
    let get = |field_name: &str| -> io::Result<String> {
        field(&json, field_name)
            .map(str::to_owned)
            .ok_or_else(|| io::Error::other(format!("checkpoint.json lacks {field_name}")))
    };
    if get("identity")? != identity {
        return Err(io::Error::other(
            "checkpoint was made from different inputs",
        ));
    }
    let it: u32 = get("iteration")?.parse().map_err(io::Error::other)?;
    let folder = dir.join(format!("checkpoint-{it}"));
    let mut arrays = Vec::new();
    for name in ["regret", "average"] {
        let bytes = std::fs::read(folder.join(format!("{name}.bin")))?;
        let key = format!("{name}_sha256");
        if bytes.len() != action_count * 8 || sha256(&bytes) != get(&key)? {
            return Err(io::Error::other(format!(
                "checkpoint {name} does not match its digest"
            )));
        }
        arrays.push(f64s(&bytes));
    }
    let average = arrays.pop().unwrap();
    Ok((it, arrays.pop().unwrap(), average))
}

/// Run or resume the solve in `dir` until convergence, the iteration cap, or
/// (checked after each committed iteration) the time budget.
///
/// `identity` names the inputs (the caller hashes the prior, menus and
/// trees); a checkpoint or finished solve made from other inputs is refused.
/// A finished solve is not continued: its `policy.bin` is checked against
/// `solve.json` and returned as is. A checkpoint at a scheduled iteration
/// whose certificate was never written (a crash during certification) is
/// certified before iterating further, so it ends where an uninterrupted
/// run would.
pub fn run(
    dir: &Path,
    game: &Game,
    trees: &dyn Trees,
    identity: &str,
    budget_seconds: Option<f64>,
    max_iterations: u32,
) -> io::Result<Outcome> {
    use std::io::Write;
    let start = Instant::now();
    // Bound to the solver version here, so no caller can resume another
    // version's arithmetic by reusing an identity.
    let identity = &format!("solver:{SOLVER_VERSION},{identity}");
    let action_count = usize::try_from(game.menus.actions).expect("action count");
    if let Some(it) = finished(dir, identity)? {
        return Ok(Outcome::Converged(it));
    }
    let manifest = dir.join("checkpoint.json");
    let (previous, regret, average) = resume(dir, identity, action_count)?;
    let mut solver = Solver::new(game, regret, average);
    // `solve.json` is absent here, so a scheduled checkpoint may have crashed
    // anywhere inside certification; certifying again is deterministic and
    // rewrites the same files.
    if previous > 0
        && scheduled(previous)
        && certify(dir, game, trees, &solver, previous, identity)?
    {
        return Ok(Outcome::Converged(previous));
    }
    for it in previous + 1..=max_iterations {
        let began = Instant::now();
        solver.update(game, trees, 0, it);
        solver.update(game, trees, 1, it);
        let folder = dir.join(format!("checkpoint-{it}"));
        std::fs::create_dir_all(&folder)?;
        let regret = f64_bytes(&solver.regret);
        let average = f64_bytes(&solver.average);
        write_atomic(&folder.join("regret.bin"), &regret)?;
        write_atomic(&folder.join("average.bin"), &average)?;
        // The arrays and the folder's own entry reach disk before the
        // manifest names them, and the manifest before the old generation
        // goes.
        sync_dir(&folder)?;
        sync_dir(dir)?;
        let committed = format!(
            "{{\"iteration\":{it},\"regret_sha256\":\"{}\",\"average_sha256\":\"{}\",\"identity\":\"{identity}\",\"actions\":{action_count}}}\n",
            sha256(&regret),
            sha256(&average)
        );
        write_atomic(&manifest, committed.as_bytes())?;
        sync_dir(dir)?;
        // The previous generation always exists here: it is either the
        // checkpoint this run resumed from, verified above, or the one the
        // previous iteration committed.
        if it > 1 {
            std::fs::remove_dir_all(dir.join(format!("checkpoint-{}", it - 1)))?;
            sync_dir(dir)?;
        }
        let mut curve = std::fs::OpenOptions::new()
            .create(true)
            .append(true)
            .open(dir.join("curve.jsonl"))?;
        let seconds = began.elapsed().as_secs_f64();
        writeln!(curve, "{{\"iteration\":{it},\"seconds\":{seconds:.3}}}")?;
        if scheduled(it) && certify(dir, game, trees, &solver, it, identity)? {
            return Ok(Outcome::Converged(it));
        }
        if budget_seconds.is_some_and(|budget| start.elapsed().as_secs_f64() >= budget) {
            return Ok(Outcome::Paused(it));
        }
    }
    Ok(Outcome::Capped(max_iterations))
}
