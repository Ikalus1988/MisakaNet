//! `misakanet` — MisakaNet single-binary CLI + stdio MCP.
//!
//! Searches the MisakaNet failure-lesson corpus (`data/lessons.json` in the repository
//! checkout) using BM25 + metadata weighting, and exposes `search`/`get_lesson` subcommands
//! plus a stdio MCP surface (planned). Reading needs no account; a token lifts anonymous limits.
//!
//! This is the Rust half of the decision-queue pilot (#2503/#2504): a single, dependency-light
//! binary that ships alongside — not instead of — the Python implementation.

mod cli;
mod corpus;
mod mcp;
mod search;

use clap::Parser;

use cli::Cli;

fn main() {
    let cli = Cli::parse();
    if let Err(e) = cli.run() {
        eprintln!("{e}");
        std::process::exit(2);
    }
}
