"""ADK 2.0 Workflow Graph for KubeInspector.

Defines a static Workflow at the module level that routes:
  START → TriageAgent → InvestigatorAgent → END

Agents communicate via the ADK 2.0 Task API. The workflow is executed
by the Runner in the FastAPI endpoint.
"""

from google.adk import Workflow
from google.adk.workflow import Edge, START

from app.agents.triage_agent import triage_agent
from app.agents.investigator_agent import investigator_agent

kubeinspector_workflow = Workflow(
    name="KubeInspectorWorkflow",
    description="Routes Kubernetes troubleshooting from triage to investigation.",
    edges=[
        Edge(from_node=START, to_node=triage_agent),
        Edge(from_node=triage_agent, to_node=investigator_agent),
    ],
)
