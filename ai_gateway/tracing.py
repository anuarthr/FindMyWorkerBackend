"""What a call to a model leaves in the trace of the answer (ai_traces), with OpenTelemetry's names."""
from ai_traces import attributes as names

from .client import usage


def asked(deployment, body, attempt):
    """Before the call: which model and with what settings."""
    return {
        names.OPERATION: 'chat',
        names.PROVIDER: deployment.provider,
        names.REQUEST_MODEL: deployment.model,
        names.REASONING_LEVEL: deployment.reasoning_effort,
        names.TEMPERATURE: body.get('temperature'),
        names.MAX_TOKENS: body.get('max_completion_tokens'),
        names.DEPLOYMENT: deployment.id,
        names.ATTEMPT: attempt,
    }


def answered(payload, model):
    """After it: who says that answered, what it spent and why it stopped writing."""
    input_tokens, output_tokens = usage(payload)
    finish_reason = _at(payload, 'choices', 0, 'finish_reason')
    return {
        names.RESPONSE_MODEL: model,
        names.INPUT_TOKENS: input_tokens,
        names.OUTPUT_TOKENS: output_tokens,
        names.REASONING_TOKENS: _at(payload, 'usage', 'completion_tokens_details', 'reasoning_tokens'),
        names.FINISH_REASONS: [finish_reason] if finish_reason else None,
    }


def _at(payload, *path):
    """What is there in a JSON that comes from outside, or None."""
    for step in path:
        try:
            payload = payload[step]
        except (KeyError, IndexError, TypeError):
            return None
    return payload
