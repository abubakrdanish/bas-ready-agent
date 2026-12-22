"""GST coding agent: reads a frozen quarter, asks one model to code each row, computes BAS in code.

Modules:
  schema.py     input fields the model may see, output fields, flag list, tax codes
  quarter.py    load a quarter from frozen CSV files (never live Xero)
  tools.py      the model's tools (duplicate lookup, result submission) and output validation
  providers.py  model API adapters (raw HTTPS, no SDK) and an offline scripted stand-in
  runner.py     the agent loop: batches, tool calls, retries, usage and timing
  bas.py        G1, 1A, 1B from the agent's output (never computed by a model)
  integrity.py  SHA-256 checks of the frozen prompt, tools, harness and test set
"""
