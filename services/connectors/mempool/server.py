"""Symon Blockchain MCP. Stdio and loopback HTTP share this explicit read-only catalog."""
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.tools import Tool
from mcp.types import ToolAnnotations

from backend import Backend
from mempool_rest import Rest
from mempool_ws import Streams


read = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)


def create_server(backend: Backend, **settings) -> FastMCP:
    rest = Rest(backend)
    functions = (
        rest.get_difficulty_adjustment, rest.get_price, rest.get_historical_price,
        rest.get_recommended_fees, rest.get_mempool_blocks_fees,
        rest.get_mining_pools, rest.get_mining_pool, rest.get_mining_blocks_fees,
        rest.get_mempool_info, rest.get_mempool_recent, rest.get_mempool_txids,
        rest.get_blocks, rest.get_block, rest.get_block_txids, rest.get_block_txs,
        rest.get_block_status, rest.get_block_header, rest.get_block_txid_by_index,
        rest.get_block_tip_height, rest.get_block_tip_hash, rest.get_block_by_height,
        rest.get_address_info, rest.get_address_txs, rest.get_address_txs_chain,
        rest.get_address_txs_mempool, rest.get_address_utxo,
        rest.get_tx_info, rest.get_tx_status, rest.get_tx_hex, rest.get_tx_outspend,
        rest.get_tx_outspends, rest.get_tx_merkleblock_proof, Streams(backend).sample_stream,
    )
    tools = []
    for fn in functions:
        tool = Tool.from_function(fn, annotations=read, structured_output=True)
        # FastMCP's default argument models silently discard extra fields.
        model = tool.fn_metadata.arg_model
        model.model_config.update(extra="forbid", strict=True, hide_input_in_errors=True)
        model.model_rebuild(force=True)
        tool.parameters = model.model_json_schema(by_alias=True)
        tools.append(tool)
    return FastMCP("Symon Blockchain", tools=tools, **settings)


if __name__ == "__main__":
    mcp = create_server(Backend.from_env())
    mcp.run(transport="stdio")
