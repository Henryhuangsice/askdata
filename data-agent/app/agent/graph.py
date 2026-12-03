"""Agent graph (智能体流程图)."""
from langgraph.graph import END, START, StateGraph

from app.agent import nodes as n
from app.agent.context import DataAgentContext
from app.agent.state import DataAgentState


def build_graph():
    g = StateGraph(state_schema=DataAgentState, context_schema=DataAgentContext)
    g.add_node("use_plan", n.use_plan)
    g.add_node("understand", n.understand)
    g.add_node("respond", n.respond)
    g.add_node("retrieve", n.retrieve)
    g.add_node("build_context", n.build_context)
    g.add_node("plan", n.plan)
    g.add_node("compile", n.compile_sql)
    g.add_node("attribute", n.attribute)
    g.add_node("generate_sql", n.generate_sql)
    g.add_node("guard", n.guard)
    g.add_node("correct_sql", n.correct_sql)
    g.add_node("execute", n.execute)
    g.add_node("assess", n.assess)
    g.add_node("answer", n.answer)
    g.add_node("fail", n.fail)

    g.add_conditional_edges(START, n.route_start, {"use_plan": "use_plan", "understand": "understand"})
    g.add_edge("use_plan", "compile")
    g.add_conditional_edges("understand", n.route_intent, {"retrieve": "retrieve", "respond": "respond"})
    g.add_edge("respond", END)
    g.add_edge("retrieve", "build_context")
    g.add_edge("build_context", "plan")
    g.add_conditional_edges("plan", n.route_plan,
                            {"compile": "compile", "generate_sql": "generate_sql", "attribute": "attribute",
                             "respond": "respond"})
    g.add_conditional_edges("attribute", n.route_attribute, {"answer": "answer", "fail": "fail"})
    g.add_conditional_edges("compile", n.route_compile, {"guard": "guard", "generate_sql": "generate_sql", "fail": "fail", "end": END})
    g.add_edge("generate_sql", "guard")
    g.add_conditional_edges("guard", n.route_after_check("execute"),
                            {"execute": "execute", "correct_sql": "correct_sql", "fail": "fail"})
    g.add_edge("correct_sql", "guard")
    g.add_conditional_edges("execute", n.route_after_check("assess"),
                            {"assess": "assess", "correct_sql": "correct_sql", "fail": "fail"})
    g.add_conditional_edges("assess", n.route_assess, {"answer": "answer", "end": END})
    g.add_edge("answer", END)
    g.add_edge("fail", END)
    return g.compile()


graph = build_graph()
