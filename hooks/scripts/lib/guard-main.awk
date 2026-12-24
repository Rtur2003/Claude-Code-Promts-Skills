{ payload = payload $0 "\n" }

END {
  parse_payload(payload)
  work_places(field["cwd"], ENVIRON["CLAUDE_PROJECT_DIR"], ENVIRON["HOME"])
  classify(field["tool_input.command"], field["tool_name"] == "PowerShell")
  # A command that a skill runs while it loads has nobody to ask, so Claude Code treats "ask"
  # as "deny" there. Say so, and how to go on.
  if (verdict == "ask" && field["hook_event_name"] == "PreSkillShellCommand") {
    verdict = "deny"
    reason = reason " (Not run while the skill loads, where nobody can be asked. Run it as a normal command to be asked.)"
  }
  if (verdict != "") decide(verdict, reason)
}
