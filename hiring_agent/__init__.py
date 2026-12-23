"""
An assistant that finds who to hire and never hires (IA-04).

A person says what they need; a model searches, compares and proposes up to
three workers with a reason for each and a draft of the request. No tool here
creates an order: a proposal is where the agent stops, and creating the order
is a separate step that only the person can take.

The API answers with it when HIRING_AGENT_ENABLED is on. See docs/HIRING_AGENT.md
for the agent and docs/AGENT_API.md for the endpoints.
"""
