"""LangGraph `StateGraph` wiring and SQLite checkpointer factory for BidOps Swarm."""

from __future__ import annotations

import logging
from pathlib import Path
import sqlite3
from typing import TYPE_CHECKING, Any, Callable, Literal

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

from backend.graph.nodes import (
    EventSink,
    bid_qualifier,
    export,
    fit_gap_agent,
    human_review,
    red_team_reviewer,
    rfp_decomposer,
    safe_architect,
)
from backend.graph.state import BidOpsState, StepEvent
from backend.kb_client import KBClient
from backend.llm import LLMRouter

if TYPE_CHECKING:
    from backend.history import RunIndex

logger = logging.getLogger(__name__)

NODE_ORDER: list[str] = [
    "rfp_decomposer",
    "bid_qualifier",
    "fit_gap_agent",
    "safe_architect",
    "red_team_reviewer",
]


def make_checkpointer(db_path: str | Path) -> SqliteSaver:
    """Create a thread-safe `SqliteSaver` persisted at `db_path` (supports `:memory:`)."""
    raw = str(db_path)
    if raw != ":memory:":
        path_obj = Path(raw)
        path_obj.parent.mkdir(parents=True, exist_ok=True)
        conn_target = str(path_obj)
    else:
        conn_target = ":memory:"

    conn = sqlite3.connect(conn_target, check_same_thread=False)
    serde = JsonPlusSerializer(
        allowed_msgpack_modules=[
            ("backend.graph.state", "BidOpsState"),
            ("backend.graph.state", "BidQualificationOutput"),
            ("backend.graph.state", "Citation"),
            ("backend.graph.state", "ClarificationQuestion"),
            ("backend.graph.state", "Epic"),
            ("backend.graph.state", "FitGapAssessment"),
            ("backend.graph.state", "FitGapItem"),
            ("backend.graph.state", "FitScore"),
            ("backend.graph.state", "GoNoGoAssessment"),
            ("backend.graph.state", "GoNoGoDimension"),
            ("backend.graph.state", "KBChunk"),
            ("backend.graph.state", "RedTeamReport"),
            ("backend.graph.state", "RequirementItem"),
            ("backend.graph.state", "RequirementList"),
            ("backend.graph.state", "RfpChunk"),
            ("backend.graph.state", "RiskItem"),
            ("backend.graph.state", "SafePlan"),
            ("backend.graph.state", "Severity"),
            ("backend.graph.state", "StepEvent"),
            ("backend.graph.state", "UserStory"),
        ]
    )
    saver = SqliteSaver(conn, serde=serde)
    saver.setup()
    return saver


def _compose_sink(
    event_sink: Callable[[StepEvent], None] | None,
    run_index: "RunIndex | None",
) -> EventSink | None:
    if run_index is None:
        return event_sink

    def _fan_out(event: StepEvent) -> None:
        if event_sink is not None:
            event_sink(event)
        try:
            run_index.apply_step_event(event)
        except Exception:  # never let index bookkeeping break the graph
            logger.exception("rfp_runs sync failed for thread %s", event.thread_id)

    return _fan_out


def _route_after_qualifier(
    state: BidOpsState | dict[str, Any],
) -> Literal["fit_gap_agent", "__end__"]:
    bid_state = state if isinstance(state, BidOpsState) else BidOpsState.model_validate(state)
    if (
        bid_state.stop_on_no_bid
        and bid_state.go_no_go is not None
        and bid_state.go_no_go.decision == "NO_BID"
    ):
        return END
    return "fit_gap_agent"


def _route_after_red_team(
    state: BidOpsState | dict[str, Any],
) -> Literal["safe_architect", "human_review"]:
    bid_state = state if isinstance(state, BidOpsState) else BidOpsState.model_validate(state)
    if bid_state.has_critical_risk() and bid_state.revision_count < bid_state.max_revisions:
        return "safe_architect"
    return "human_review"


def build_graph(
    checkpointer: Any = None,
    kb_client: KBClient | None = None,
    llm: LLMRouter | None = None,
    event_sink: Callable[[StepEvent], None] | None = None,
    run_index: "RunIndex | None" = None,
) -> Any:
    """Compile the 4-agent + HITL + export `StateGraph(BidOpsState)`.

    When `run_index` is provided, every `StepEvent` is fanned out to it so the `rfp_runs`
    table tracks HITL pause (`awaiting_approval`), approval, export, and errors.
    """
    sink: EventSink | None = _compose_sink(event_sink, run_index)

    def _decomposer_node(state: BidOpsState) -> dict[str, Any]:
        return rfp_decomposer(state, llm=llm, event_sink=sink)

    def _qualifier_node(state: BidOpsState) -> dict[str, Any]:
        return bid_qualifier(state, llm=llm, event_sink=sink)

    def _fit_gap_node(state: BidOpsState) -> dict[str, Any]:
        return fit_gap_agent(state, kb_client=kb_client, llm=llm, event_sink=sink)

    def _safe_node(state: BidOpsState) -> dict[str, Any]:
        return safe_architect(state, llm=llm, event_sink=sink)

    def _red_team_node(state: BidOpsState) -> dict[str, Any]:
        return red_team_reviewer(state, llm=llm, event_sink=sink)

    def _human_node(state: BidOpsState) -> dict[str, Any]:
        return human_review(state, event_sink=sink)

    def _export_node(state: BidOpsState) -> dict[str, Any]:
        return export(state, event_sink=sink)

    builder = StateGraph(BidOpsState)
    builder.add_node("rfp_decomposer", _decomposer_node)
    builder.add_node("bid_qualifier", _qualifier_node)
    builder.add_node("fit_gap_agent", _fit_gap_node)
    builder.add_node("safe_architect", _safe_node)
    builder.add_node("red_team_reviewer", _red_team_node)
    builder.add_node("human_review", _human_node)
    builder.add_node("export", _export_node)

    builder.add_edge(START, "rfp_decomposer")
    builder.add_edge("rfp_decomposer", "bid_qualifier")
    builder.add_conditional_edges(
        "bid_qualifier",
        _route_after_qualifier,
        {
            "fit_gap_agent": "fit_gap_agent",
            END: END,
        },
    )
    builder.add_edge("fit_gap_agent", "safe_architect")
    builder.add_edge("safe_architect", "red_team_reviewer")
    builder.add_conditional_edges(
        "red_team_reviewer",
        _route_after_red_team,
        {
            "safe_architect": "safe_architect",
            "human_review": "human_review",
        },
    )
    builder.add_edge("human_review", "export")
    builder.add_edge("export", END)

    return builder.compile(checkpointer=checkpointer)
