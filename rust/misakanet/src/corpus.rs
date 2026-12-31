//! Corpus loading: resolves the repository root and reads `data/lessons.json`.
//!
//! Resolution order:
//! 1. `MISAKANET_DATA_DIR` env var (a directory containing `lessons.json`, or the file itself)
//! 2. `data/lessons.json` relative to the current working directory
//! 3. `data/lessons.json` relative to the executable's `..`/`..`/`..` (mirrors the Python
//!    engine's `Path(__file__).parent.parent.parent` layout)
//!
//! Each lesson record is a JSON object whose fields mirror the Python corpus:
//! `id`, `title`, `domain`, `tags`, `summary`, `preview`, `trigger`, etc.

use serde::{Deserialize, Serialize};
use std::path::{PathBuf};

/// One lesson record, deserialized from `data/lessons.json`.
#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct Lesson {
    pub id: String,
    pub title: String,
    pub domain: String,
    #[serde(default)]
    pub tags: Vec<String>,
    #[serde(default)]
    pub summary: String,
    #[serde(default)]
    pub preview: String,
    #[serde(default)]
    pub trigger: String,
    #[serde(default)]
    pub status: String,
    #[serde(default)]
    pub evidence_level: String,
}

/// Result of resolving the corpus directory.
#[derive(Debug, Clone)]
pub struct CorpusDir {
    /// Directory containing `lessons.json` (typically the repo root).
    #[allow(dead_code)] // intended for callers that need the repo root (e.g. locating sibling data files)
    pub dir: PathBuf,
    /// Full path to `lessons.json`.
    pub lessons_json: PathBuf,
}

/// Resolve the directory that holds `data/lessons.json`.
pub fn resolve_corpus_dir() -> Result<CorpusDir, String> {
    // 1. Env override.
    if let Ok(dir) = std::env::var("MISAKANET_DATA_DIR") {
        let p = PathBuf::from(dir.clone());
        let file = if p.is_dir() { p.join("lessons.json") } else { p };
        if file.is_file() {
            return Ok(CorpusDir { dir: PathBuf::from(&dir), lessons_json: file });
        }
        return Err(format!("MISAKANET_DATA_DIR={dir:?} does not point at a lessons.json"));
    }

    // 2. Relative to cwd.
    let cwd_file = PathBuf::from("data/lessons.json");
    if cwd_file.is_file() {
        return Ok(CorpusDir {
            dir: std::env::current_dir().unwrap_or_default(),
            lessons_json: cwd_file,
        });
    }

    // 3. Relative to the executable (repo root = exe.parent().parent().parent()).
    if let Ok(exe) = std::env::current_exe() {
        let mut repo = exe.clone();
        repo.pop(); // exe -> bin dir
        repo.pop(); // -> crate dir
        repo.pop(); // -> rust dir -> repo root
        let candidate = repo.join("data/lessons.json");
        if candidate.is_file() {
            return Ok(CorpusDir {
                dir: repo,
                lessons_json: candidate,
            });
        }
        let _ = exe;
    }

    Err("could not locate data/lessons.json (set MISAKANET_DATA_DIR or run from the repo root)".into())
}

/// Load every lesson from `data/lessons.json`.
pub fn load_lessons() -> Result<Vec<Lesson>, String> {
    let CorpusDir { lessons_json, .. } = resolve_corpus_dir()?;
    let text = std::fs::read_to_string(&lessons_json)
        .map_err(|e| format!("reading {}: {e}", lessons_json.display()))?;
    let lessons: Vec<Lesson> = serde_json::from_str(&text)
        .map_err(|e| format!("parsing {}: {e}", lessons_json.display()))?;
    Ok(lessons)
}

/// Normalize a token into lowercase terms (whitespace + punctuation split).
pub fn tokenize(text: &str) -> Vec<String> {
    text.split(|c: char| !c.is_alphanumeric())
        .filter(|t| !t.is_empty())
        .map(|t| t.to_lowercase())
        .collect()
}

/// Build a searchable document view from lessons (title + summary + tags).
pub struct Corpus {
    pub lessons: Vec<Lesson>,
    /// Terms per lesson: (lesson index -> sorted unique terms).
    pub terms: Vec<Vec<String>>,
}

impl Corpus {
    pub fn from_lessons(lessons: Vec<Lesson>) -> Self {
        let terms: Vec<Vec<String>> = lessons
            .iter()
            .map(|l| {
                let mut acc: Vec<String> = Vec::new();
                acc.extend(tokenize(&l.title));
                acc.extend(tokenize(&l.summary));
                acc.extend(tokenize(&l.preview));
                acc.extend(tokenize(&l.trigger));
                for tag in &l.tags {
                    acc.extend(tokenize(tag));
                }
                acc.sort_unstable();
                acc.dedup();
                acc
            })
            .collect();
        Self { lessons, terms }
    }

    #[allow(dead_code)] // kept as part of the public Corpus API for future callers
    pub fn is_empty(&self) -> bool {
        self.lessons.is_empty()
    }

    #[allow(dead_code)] // kept as part of the public Corpus API for future callers
    pub fn len(&self) -> usize {
        self.lessons.len()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn tokenize_splits_and_lowercases() {
        assert_eq!(
            tokenize("Hello, WORLD! foo-bar 123"),
            vec!["hello", "world", "foo", "bar", "123"]
        );
        assert_eq!(tokenize("   "), Vec::<String>::new());
        assert_eq!(tokenize(""), Vec::<String>::new());
    }

    #[test]
    fn corpus_deduplicates_terms() {
        let lessons = vec![Lesson {
            id: "x".into(),
            title: "a a b".into(),
            domain: "d".into(),
            tags: vec!["d".into(), "d".into()],
            summary: "".into(),
            preview: "".into(),
            trigger: "".into(),
            status: "".into(),
            evidence_level: "".into(),
        }];
        let c = Corpus::from_lessons(lessons);
        assert_eq!(c.terms[0], vec!["a", "b", "d"]);
    }
}
