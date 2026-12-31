//! Command-line interface for `misakanet`.
//!
//! Mirrors the Python `misakanet` CLI (`misakanet/cli/search.py`): a `search` subcommand
//! and a `get` subcommand, with a shared connection group (`--token`, `--client-id`,
//! `--endpoint`, `--timeout`) used when talking to the remote endpoint.

use crate::corpus::{Corpus, load_lessons};
use crate::search::{search, SearchParams};
use clap::{Args, Parser, Subcommand};

/// `misakanet` — search MisakaNet failure lessons by the error text you are looking at.
#[derive(Debug, Parser)]
#[command(name = "misakanet", author, version, about, long_about = None)]
pub struct Cli {
    #[command(subcommand)]
    pub command: Commands,
}

impl Cli {
    pub fn run(self) -> Result<(), String> {
        match self.command {
            Commands::Search(args) => run_search(args),
            Commands::Get(args) => run_get(args),
        }
    }
}

#[derive(Debug, Subcommand)]
pub enum Commands {
    /// Search the lesson corpus by error text / keyword.
    Search(SearchArgs),
    /// Fetch one lesson's full text by id or path.
    Get(GetArgs),
}

/// Shared connection arguments (mirrors the Python CLI's `_common_connection_args`).
#[derive(Debug, Args)]
pub struct ConnectArgs {
    #[arg(long, default_value = "", help = "Bearer token (defaults to $MISAKANET_TOKEN)")]
    token: String,
    #[arg(long, default_value = "", help = "stable pseudonym for this client (defaults to $MISAKANET_CLIENT_ID)")]
    client_id: String,
    #[arg(long, default_value = "", help = "override the endpoint (defaults to misakanet.org/mcp)")]
    endpoint: String,
    #[arg(long, default_value = "30", value_parser = clap::value_parser!(f64), help = "request timeout, 1-120 seconds (default 30)")]
    timeout: f64,
}

#[derive(Debug, Args)]
pub struct SearchArgs {
    /// The most distinctive fragment of the error text.
    query: String,
    /// How many lessons to show, 1-40 (default 5).
    #[arg(short = 'n', long = "top", default_value = "5", value_parser = clap::value_parser!(usize), help = "how many lessons to show, 1-40 (default 5)")]
    top: usize,
    /// Filter by lesson domain (e.g. python, devops).
    #[arg(long = "domain", value_name = "DOMAIN")]
    domain: Option<String>,
    /// Detail level of each result (default: compact).
    #[arg(long = "detail", value_name = "LEVEL", value_enum, default_value = "compact")]
    detail: DetailLevel,
    /// Filter results by kind (all/lessons/evidence/related).
    #[arg(long = "kind", value_enum, default_value = "all")]
    kind: Kind,
    /// Print results as JSON.
    #[arg(long = "json")]
    json: bool,
    #[command(flatten)]
    connect: ConnectArgs,
}

#[derive(Debug, Clone, clap::ValueEnum)]
pub enum DetailLevel {
    Compact,
    Summary,
    Full,
}

#[derive(Debug, Clone, clap::ValueEnum)]
pub enum Kind {
    All,
    Lessons,
    Evidence,
    Related,
}

#[derive(Debug, Args)]
pub struct GetArgs {
    /// Lesson id (filename stem) or path (e.g. lessons/core/x.md).
    reference: String,
    /// Force `id` field.
    #[arg(long = "id", conflicts_with = "path")]
    id: Option<String>,
    /// Force `path` field.
    #[arg(long = "path", conflicts_with = "id")]
    path: Option<String>,
    /// Print as JSON.
    #[arg(long = "json")]
    json: bool,
    #[command(flatten)]
    connect: ConnectArgs,
}

fn run_search(args: SearchArgs) -> Result<(), String> {
    let lessons = load_lessons()?;
    let corpus = Corpus::from_lessons(lessons);
    let params = SearchParams {
        top: args.top,
        domain: args.domain,
        ..SearchParams::defaults()
    };
    let results = search(&corpus, &args.query, &params);

    if args.json {
        print_json(&results)?;
        return Ok(());
    }

    if results.is_empty() {
        println!("no lessons matched \"{}\"", args.query);
        return Ok(());
    }

    for (i, r) in results.iter().enumerate() {
        match args.detail {
            DetailLevel::Compact => {
                println!("{}. {} [{}]  {:.2}", i + 1, r.title, r.domain, r.score);
            }
            DetailLevel::Summary => {
                println!(
                    "{}. {} [{}]  {:.2}\n   {}",
                    i + 1, r.title, r.domain, r.score, r.summary
                );
            }
            DetailLevel::Full => {
                println!(
                    "{}. {} [{}]  {:.2}\n   id: {}\n   {}\n",
                    i + 1, r.title, r.domain, r.score, r.id, r.preview
                );
            }
        }
    }
    Ok(())
}

fn run_get(args: GetArgs) -> Result<(), String> {
    let lessons = load_lessons()?;
    let is_path = classify(&args.reference);

    let lesson = lessons.iter().find(|l| {
        if let Some(ref i) = args.id {
            l.id == *i
        } else if let Some(ref p) = args.path {
            lesson_id_from_path(p) == l.id
        } else if is_path {
            lesson_id_from_path(&args.reference) == l.id
        } else {
            l.id == args.reference
        }
    });

    let Some(lesson) = lesson.cloned() else {
        println!("lesson not found: {}", args.reference);
        return Ok(());
    };

    if args.json {
        print_json(&lesson)?;
        return Ok(());
    }

    println!("{}", lesson.preview);
    Ok(())
}

/// Extract a lesson id from a path like `lessons/core/x.md` -> `x`.
fn lesson_id_from_path(path: &str) -> String {
    path.trim_start_matches("lessons/")
        .trim_end_matches(".md")
        .rsplit_once('/')
        .map(|(_, stem)| stem.to_string())
        .unwrap_or_else(|| path.trim_start_matches("lessons/").trim_end_matches(".md").to_string())
}

fn classify(reference: &str) -> bool {
    reference.starts_with("lessons/") || reference.contains('/') || reference.ends_with(".md")
}

fn print_json<T: serde::Serialize>(value: &T) -> Result<(), String> {
    let s = serde_json::to_string_pretty(value).map_err(|e| format!("serializing JSON: {e}"))?;
    println!("{s}");
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn classify_detects_path() {
        assert!(classify("lessons/core/x.md"));
        assert!(classify("some/thing"));
        assert!(classify("x.md"));
        assert!(!classify("auto-merge-ci-pipeline"));
    }

    #[test]
    fn lesson_id_from_path_strips_prefix_and_suffix() {
        assert_eq!(lesson_id_from_path("lessons/core/auto-merge-ci-pipeline.md"), "auto-merge-ci-pipeline");
        assert_eq!(lesson_id_from_path("x.md"), "x");
    }
}
