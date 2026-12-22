{ payload = payload $0 "\n" }

END {
  parse_payload(payload)
  text = field["tool_input.content"] "\n" field["tool_input.new_string"] "\n" field["tool_input.new_source"]
  # A key that the edit only carries along was in the file before; blank it and look for others.
  while ((found = find_secret(text)) != "" && index(field["tool_input.old_string"], secret_value)) {
    at = index(text, secret_value)
    text = substr(text, 1, at - 1) " " substr(text, at + length(secret_value))
  }
  if (found != "")
    decide("deny", "This write contains what looks like a live credential: " found ". Reference an environment variable or secret manager instead. If it is a documentation placeholder, make that obvious, for example by including EXAMPLE in it.")
}
