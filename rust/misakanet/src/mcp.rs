//! Stdio MCP surface (planned for #2505).
//!
//! The binary's MVP exposes `search`/`get` subcommands; the stdio MCP server
//! (`misakanet_search`, `misakanet_get_lesson`, …) is the next sub-issue (#2505).
//! This module exists so `main.rs` compiles and documents the intended surface.

/// Placeholder: no MCP command yet. Returns a helpful message.
#[allow(dead_code)] // intentional stub for the stdio MCP surface (#2505)
pub fn run_mcp() -> Result<(), String> {
    Err("stdio MCP not yet implemented in this milestone (see #2505); use `misakanet search` / `misakanet get` instead".into())
}

#[cfg(test)]
mod tests {
    #[test]
    fn mcp_placeholder_reports_unimplemented() {
        let err = super::run_mcp().unwrap_err();
        assert!(err.contains("not yet implemented"));
    }
}
