"""pvpp_mcp_connector: a transparent stdio proxy that puts an MCP client's governed tool calls through the Governor Gate in advisory
mode. Standard library only. Beta reference connector (Build 2.3.268): it advises and never blocks. Not for production."""
ADVICE_KEY = "pvpp.governor/advice"
ADVICE_TAG = "[PV-PP Governor advisory]"
ADVICE_TAIL = "advisory: the call was passed through regardless"
__version__ = "0.1.0-beta"
