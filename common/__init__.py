"""Shared code for every MCP server in this repository (servers/) and for the dashboard.

  paths     where runtime data lives (the data/ folder, never uploaded)
  usage     record and read token counts for the dashboard
  pause     the pause switch the dashboard sets for each server
  tools     a decorator that adds pause, error handling and usage recording to a tool
  launcher  start the dashboard in the background when a server starts
"""
