//! BM25 + metadata-weighted search over the lesson corpus.
//!
//! Mirrors the Python engine's ranking (`misakanet/search/engine.py`): BM25 over
//! title/summary/tags/trigger terms, plus domain/status/title/evidence metadata bonuses.
//!
//! # Ranking
//!
//! `score = bm25_weight * bm25 + metadata_weight * metadata + baseline_weight * baseline`
//! where the default weights (0.65 / 0.20 / 0.15) match the Python defaults exposed through
//! `bm25_weight`/`metadata_weight`/`baseline_weight` tool parameters.

use crate::corpus::{Corpus, Lesson};
use serde::Serialize;
use std::collections::HashMap;

const K1: f64 = 1.2;
const B: f64 = 0.75;

// Python defaults exposed via tool parameters.
const DEFAULT_BM25_WEIGHT: f64 = 0.65;
const DEFAULT_METADATA_WEIGHT: f64 = 0.20;
const DEFAULT_BASELINE_WEIGHT: f64 = 0.15;

// Metadata bonuses (mirror the Python engine's constants).
const WEIGHT_DOMAIN_MATCH: f64 = 0.25;
const WEIGHT_TITLE_EXACT: f64 = 0.8;
const WEIGHT_TITLE_PARTIAL: f64 = 0.4;
const WEIGHT_HAS_REF: f64 = 0.12;

/// Parameters that tune the composite score.
#[derive(Debug, Clone, Default)]
pub struct SearchParams {
    /// How many results to return (default 5).
    pub top: usize,
    /// Optional domain filter.
    pub domain: Option<String>,
    /// BM25 keyword weight (0-1).
    pub bm25_weight: f64,
    /// Metadata bonus weight (0-1).
    pub metadata_weight: f64,
    /// Baseline popularity weight (0-1).
    pub baseline_weight: f64,
    /// Whether to include stale/superseded lessons.
    pub include_stale: bool,
}

impl SearchParams {
    pub fn defaults() -> Self {
        Self {
            top: 5,
            domain: None,
            bm25_weight: DEFAULT_BM25_WEIGHT,
            metadata_weight: DEFAULT_METADATA_WEIGHT,
            baseline_weight: DEFAULT_BASELINE_WEIGHT,
            include_stale: false,
        }
    }
}

/// A ranked search result.
#[derive(Debug, Clone, Serialize)]
pub struct SearchResult {
    pub id: String,
    pub title: String,
    pub domain: String,
    pub summary: String,
    pub preview: String,
    pub score: f64,
}

/// BM25 index state computed lazily from the corpus.
struct Index {
    n: usize,
    avgdl: f64,
    /// doc_freq per term -> number of docs containing the term.
    df: HashMap<String, usize>,
    /// term frequency per doc: doc_idx -> term -> count.
    tf: Vec<HashMap<String, usize>>,
    /// document length (number of terms) per doc.
    dl: Vec<usize>,
}

impl Index {
    fn build(corpus: &Corpus) -> Self {
        let n = corpus.len();
        let mut df: HashMap<String, usize> = HashMap::new();
        let mut tf: Vec<HashMap<String, usize>> = Vec::with_capacity(n);
        let mut dl: Vec<usize> = Vec::with_capacity(n);
        let mut total_len = 0usize;

        for terms in &corpus.terms {
            let mut counts: HashMap<String, usize> = HashMap::new();
            for term in terms {
                *counts.entry(term.clone()).or_insert(0) += 1;
            }
            let len = terms.len();
            total_len += len;
            dl.push(len);
            // Keep the counts for df, then move into tf.
            for term in counts.keys() {
                *df.entry(term.clone()).or_insert(0) += 1;
            }
            tf.push(counts);
        }

        let avgdl = if n > 0 { total_len as f64 / n as f64 } else { 0.0 };
        Self { n, avgdl, df, tf, dl }
    }

    /// BM25 score of `doc` for `query_terms`.
    fn bm25(&self, doc: usize, query_terms: &[String]) -> f64 {
        let mut score = 0.0;
        for term in query_terms {
            let Some(&df) = self.df.get(term) else { continue };
            let Some(tf) = self.tf[doc].get(term) else { continue };
            let idf = ((self.n as f64 - df as f64 + 0.5) / (df as f64 + 0.5)).ln().max(0.0);
            let numerator = *tf as f64 * (K1 + 1.0);
            let denominator = *tf as f64 + K1 * (1.0 - B + B * (self.dl[doc] as f64 / self.avgdl));
            score += idf * numerator / denominator;
        }
        score
    }
}

/// Run a search and return ranked results.
pub fn search(corpus: &Corpus, query: &str, params: &SearchParams) -> Vec<SearchResult> {
    let query_terms: Vec<String> = crate::corpus::tokenize(query);
    if query_terms.is_empty() {
        return Vec::new();
    }

    let index = Index::build(corpus);

    // Baseline score per lesson: evidence_level / status popularity (cheap proxy).
    let baseline: Vec<f64> = corpus.lessons.iter().map(baseline_score).collect();

    let mut scored: Vec<(usize, f64)> = Vec::with_capacity(corpus.len());
    for (doc, lesson) in corpus.lessons.iter().enumerate() {
        // Domain filter.
        if let Some(ref d) = params.domain
            && lesson.domain != *d
        {
            continue;
        }
        // Stale filter.
        if !params.include_stale && is_stale(lesson) {
            continue;
        }

        let bm25 = index.bm25(doc, &query_terms);
        if bm25 == 0.0 && !has_term_overlap(doc, &query_terms, corpus) {
            continue;
        }
        let metadata = metadata_score(lesson, &query_terms, corpus);
        let score = params.bm25_weight * bm25
            + params.metadata_weight * metadata
            + params.baseline_weight * baseline[doc];
        scored.push((doc, score));
    }

    scored.sort_unstable_by(|a, b| b.1.partial_cmp(&a.1).unwrap_or(std::cmp::Ordering::Equal));

    scored
        .into_iter()
        .take(params.top)
        .map(|(doc, score)| SearchResult {
            id: corpus.lessons[doc].id.clone(),
            title: corpus.lessons[doc].title.clone(),
            domain: corpus.lessons[doc].domain.clone(),
            summary: corpus.lessons[doc].summary.clone(),
            preview: corpus.lessons[doc].preview.clone(),
            score,
        })
        .collect()
}

/// Whether a lesson is considered stale/superseded.
fn is_stale(lesson: &Lesson) -> bool {
    matches!(
        lesson.status.as_str(),
        "stale" | "superseded" | "archived" | "retired"
    )
}

/// Cheap popularity baseline: verified + recent lessons rank slightly higher.
fn baseline_score(lesson: &Lesson) -> f64 {
    let mut s = 0.0;
    if lesson.evidence_level == "E4" || lesson.evidence_level == "E3" {
        s += 0.5;
    }
    if lesson.status == "published" || lesson.status == "active" {
        s += 0.3;
    }
    s
}

/// Metadata bonus for a lesson against the query terms.
fn metadata_score(lesson: &Lesson, query_terms: &[String], _corpus: &Corpus) -> f64 {
    let mut s = 0.0;
    let title_l = lesson.title.to_lowercase();
    let summary_l = lesson.summary.to_lowercase();

    // Domain match bonus.
    for term in query_terms {
        if lesson.domain == *term {
            s += WEIGHT_DOMAIN_MATCH;
            break;
        }
    }

    // Title exact / partial match.
    if query_terms.iter().any(|t| title_l.contains(t.as_str()) && !t.is_empty()) {
        s += WEIGHT_TITLE_EXACT;
    } else if query_terms.iter().any(|t| summary_l.contains(t.as_str()) && !t.is_empty()) {
        s += WEIGHT_TITLE_PARTIAL;
    }

    // Evidence reference presence.
    if !lesson.evidence_level.is_empty() {
        s += WEIGHT_HAS_REF;
    }

    // Cap metadata at 1.0.
    s.min(MAX_METADATA)
}

/// Does the document contain at least one query term (to avoid zero-score hits)?
fn has_term_overlap(doc: usize, query_terms: &[String], corpus: &Corpus) -> bool {
    let terms = &corpus.terms[doc];
    query_terms.iter().any(|qt| terms.iter().any(|t| t == qt))
}

const MAX_METADATA: f64 = 1.0;

#[cfg(test)]
mod tests {
    use super::*;

    fn lesson(id: &str, title: &str, domain: &str, summary: &str, status: &str) -> Lesson {
        Lesson {
            id: id.into(),
            title: title.into(),
            domain: domain.into(),
            tags: Vec::new(),
            summary: summary.into(),
            preview: "".into(),
            trigger: "".into(),
            status: status.into(),
            evidence_level: "".into(),
        }
    }

    #[test]
    fn search_returns_ranked_results() {
        let lessons = vec![
            lesson("a", "database connection timeout", "database", "a database connection timed out", "published"),
            lesson("b", "pip install fails on proxy", "python", "pip install fails behind corporate proxy", "published"),
            lesson("c", "database migration rollback", "database", "how to rollback a database migration", "stale"),
        ];
        let corpus = Corpus::from_lessons(lessons);
        let params = SearchParams::defaults();
        let results = search(&corpus, "database timeout", &params);
        assert!(!results.is_empty());
        assert_eq!(results[0].id, "a");
        // stale lesson c should not appear when include_stale=false.
        assert!(!results.iter().any(|r| r.id == "c"));
    }

    #[test]
    fn domain_filter_restricts_results() {
        let lessons = vec![
            lesson("a", "database timeout", "database", "timeout", "published"),
            lesson("b", "pip timeout", "python", "timeout", "published"),
        ];
        let corpus = Corpus::from_lessons(lessons);
        let params = SearchParams {
            domain: Some("database".into()),
            ..SearchParams::defaults()
        };
        let results = search(&corpus, "timeout", &params);
        assert_eq!(results.len(), 1);
        assert_eq!(results[0].id, "a");
    }

    #[test]
    fn empty_query_returns_nothing() {
        let corpus = Corpus::from_lessons(vec![lesson("a", "x", "d", "y", "published")]);
        assert!(search(&corpus, "   ", &SearchParams::defaults()).is_empty());
    }
}
