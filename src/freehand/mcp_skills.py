"""Compatibility imports for callers of freehand.mcp_skills."""
from freehand.plus.mcp_skills import (
    MCP_NAME, SKILL_NAME, RUNTIME_GUIDES, MCP_PRESETS, SKILL_TEMPLATES, detect_mcp_runtimes, list_mcp,
    mutate_mcp, test_mcp, list_skills, mutate_skill, resolve_skill_urls, fetch_skill,
)

__all__ = [
    "MCP_NAME", "SKILL_NAME", "RUNTIME_GUIDES", "MCP_PRESETS", "SKILL_TEMPLATES", "detect_mcp_runtimes",
    "list_mcp", "mutate_mcp", "test_mcp", "list_skills", "mutate_skill", "resolve_skill_urls", "fetch_skill",
]
