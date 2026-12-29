import re
from pathlib import Path

from kicad_mcp_server.server import mcp


async def test_repository_skills_reference_registered_tools():
    skills = Path(__file__).resolve().parents[2] / ".agents" / "skills"
    registered = {tool.name for tool in await mcp.list_tools()}
    for name in ("kicad-board-design", "kicad-pcb-routing", "kicad-pcb-review"):
        folder = skills / name
        body = (folder / "SKILL.md").read_text(encoding="utf-8")
        assert f"name: {name}\n" in body
        assert (folder / "agents" / "openai.yaml").is_file()
        tools = set(
            re.findall(r"`((?:create|review|route|optimize|compare|check)_[a-z0-9_]+)`", body)
        )
        assert tools
        assert tools <= registered, tools - registered
