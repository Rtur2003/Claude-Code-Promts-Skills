{ payload = payload $0 "\n" }

END {
  parse_payload(payload)
  classify(field["tool_input.command"], field["tool_name"] == "PowerShell")
  if (verdict != "") decide(verdict, reason)
}
