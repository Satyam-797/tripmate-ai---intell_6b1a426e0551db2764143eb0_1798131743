"""LangGraph multi-agent workflow definition."""

from typing import Any

from langgraph.graph import END, START, StateGraph

from app.agents.final_agent import final_response_node
from app.agents.flight_agent import flight_research_node
from app.agents.hotel_agent import hotel_research_node
from app.agents.itinerary_agent import itinerary_node
from app.graph.state import TravelState


def build_travel_graph(checkpointer: Any = None) -> Any:
    """Build and compile the TripMate AI multi-agent LangGraph workflow."""
    graph = StateGraph(TravelState)

    graph.add_node("flight_agent", flight_research_node)
    graph.add_node("hotel_agent", hotel_research_node)
    graph.add_node("itinerary_agent", itinerary_node)
    graph.add_node("final_agent", final_response_node)

    # Run flight and hotel research in parallel
    graph.add_edge(START, "flight_agent")
    graph.add_edge(START, "hotel_agent")

    # Combine both before itinerary generation
    graph.add_edge("flight_agent", "itinerary_agent")
    graph.add_edge("hotel_agent", "itinerary_agent")

    graph.add_edge("itinerary_agent", "final_agent")
    graph.add_edge("final_agent", END)

    return graph.compile(checkpointer=checkpointer)
