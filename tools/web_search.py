import os

from dotenv import load_dotenv
from langchain_core.tools import tool
from linkup import LinkupClient

# Must run before the client below, which reads the key at import time
load_dotenv()

client = LinkupClient(api_key=os.getenv("LINKUP_API_KEY"))


@tool
def web_search(query: str, depth: str = "standard"):
    """
    Extracts content from web or internet.

    Use this tool whenever you want to find the specifications of an electronic product.
    The output contains answer, which acts a summary to all content found from the web search.
    Along with that it also contains the sources of information, i.e. webpages along with their specific urls
    and the summary of valuable information they contain.

    Args:
        query(string) : this specifies the question or the query that you want to search for on the web to give perfect response to the user.

        depth(string) : It can be only 'standard' or 'deep'. By default it is standard. Use 'standard' if these conditions satisfy: 1.low latency optimization is required, 2.simple or direct questions, 3.high-volume or low-latency use cases, 4.queries where the answer is likely found quickly. Use 'deep' if these conditions satisfy: 1. complex or multi-step queries, 2.cases where information is not reliably found in a single pass, 3.prompts that explicitly require several searches or sequential actions

    Returns(string):  Returns a natural language answer with source attributions.
    """

    response = client.search(
        query,
        depth = "standard",
        output_type="sourcedAnswer"
    )

    print(f"Tool Call: {response}")

    return response
