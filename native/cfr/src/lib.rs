//! Generates the inputs of the six-layer CFR pegging policy (#203):
//! optional-decision menus, per-Pone-hand game trees, action offsets, the
//! CFR+ mixture policy, its support bits and the cost of every card against
//! it.

pub mod driver;
pub mod game;
pub mod left_on_table;
pub mod menus;
pub mod solve;
pub mod support;
pub mod trees;
pub mod values;
