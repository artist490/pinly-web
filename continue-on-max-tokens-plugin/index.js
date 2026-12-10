/**
 * Plugin: Continue on max-tokens limit
 * When an AI finishes due to output token limit, automatically tells it to continue.
 */
import { createUserMessage } from '@deepseek-ai/dsh-llm'

export const Config = {
  title: 'Continue on max-tokens',
  type: 'object',
  properties: {
    enabled: { type: 'boolean', default: true },
    message: { type: 'string', default: 'Continue.' }
  }
}

export function apply(ctx, config) {
  const enabled = config.enabled ?? true
  if (!enabled) return

  ctx.on('session/event', true, ({ session, event }) => {
    // Only handle turn/end with max-tokens reason
    if (event.kind !== 'turn/end') return
    if (!event.reason || event.reason.kind !== 'max-tokens') return

    const agents = ctx.get('agents')
    if (!agents) return

    const agent = agents.getCurrent()
    if (!agent) return

    // Defer followup to avoid reentrancy during session event commitment
    queueMicrotask(() => {
      agent.followup(createUserMessage({
        content: [{ type: 'text', text: config.message ?? 'Continue.' }],
        source: { kind: 'user' }
      }))
    })
  })
}