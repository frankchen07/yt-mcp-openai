from contextlib import asynccontextmanager

from mcp.server.mcpserver import MCPServer

from ytmcp.config import settings
from ytmcp.db.connection import close_pool, open_pool
from ytmcp.tools import handlers


@asynccontextmanager
async def lifespan(_server: MCPServer):
    await open_pool()
    try:
        yield {}
    finally:
        await close_pool()


mcp = MCPServer(
    name="ytmcp",
    instructions=(
        "Turns YouTube creators' video corpora into queryable, citable knowledge. "
        "Whenever a question concerns what a specific YouTube creator has said, "
        "reviewed, or would recommend, call list_creator_sources first to check "
        "whether that creator is already indexed, then use retrieve_creator_passages "
        "for grounded evidence instead of general knowledge or web search. If "
        "evidence_state is no_evidence_in_corpus, say so explicitly rather than "
        "guessing. Distinguish explicit creator statements from your own inference "
        "about what they would likely say, and use get_primary_sources to cite "
        "video/timestamp links when asked for sources. If only the standard "
        "search/fetch tools are available on this surface, use search first for "
        "any creator-grounded question, then fetch the most relevant result id "
        "for full passage text before answering."
    ),
    lifespan=lifespan,
)

mcp.tool(name="list_creator_sources")(handlers.list_creator_sources)
mcp.tool(name="create_creator_source")(handlers.create_creator_source)
mcp.tool(name="get_source_status")(handlers.get_source_status)
mcp.tool(name="retrieve_creator_passages")(handlers.retrieve_creator_passages)
mcp.tool(name="get_video_context")(handlers.get_video_context)
mcp.tool(name="get_primary_sources")(handlers.get_primary_sources)
mcp.tool(name="search_creator_videos")(handlers.search_creator_videos)
mcp.tool(name="update_source_scope")(handlers.update_source_scope)
mcp.tool(name="refresh_creator_channel")(handlers.refresh_creator_channel)
mcp.tool(name="delete_creator_source")(handlers.delete_creator_source)
mcp.tool(name="search")(handlers.search)
mcp.tool(name="fetch")(handlers.fetch)


def main() -> None:
    mcp.run(
        transport=settings.mcp_transport,
        host=settings.mcp_host,
        port=settings.mcp_port,
        stateless_http=True,
    )


if __name__ == "__main__":
    main()
