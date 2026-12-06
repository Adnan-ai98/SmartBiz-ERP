import { useQuery } from '@tanstack/react-query'
import { api, type Paginated } from '@/lib/api'

export interface ToolCall {
  id: string
  tool: string
  arguments: Record<string, unknown>
  status: 'ok' | 'denied' | 'error'
  duration_ms: number | null
  result_summary: unknown
}

export interface AiMessage {
  id: string
  role: 'user' | 'assistant' | 'tool' | 'system'
  content: string
  sources: string[]
  /** Set when Gemini was unavailable and the offline helper answered. */
  notice?: string
  tool_calls: ToolCall[]
  input_tokens: number
  output_tokens: number
  created_at: string
}

export interface Conversation {
  id: string
  title: string
  provider: string
  model: string
  created_at: string
  updated_at: string
}

export interface ConversationDetail extends Conversation {
  messages: AiMessage[]
}

export interface AssistantTool {
  name: string
  description: string
  permissions: string[]
}

export interface Usage {
  today: string
  daily_token_quota: number
  today_totals: { requests: number; input_tokens: number; output_tokens: number }
  rows: {
    day: string
    user: string
    requests: number
    input_tokens: number
    output_tokens: number
  }[]
}

export const aiKeys = {
  conversations: ['ai', 'conversations'] as const,
  conversation: (id: string) => ['ai', 'conversation', id] as const,
  tools: ['ai', 'tools'] as const,
  usage: ['ai', 'usage'] as const,
}

export const useConversations = () =>
  useQuery({
    queryKey: aiKeys.conversations,
    queryFn: () =>
      api.get<Paginated<Conversation>>('ai/conversations/', { query: { page_size: 50 } }),
  })

export const useConversation = (id: string | null) =>
  useQuery({
    queryKey: aiKeys.conversation(id ?? ''),
    queryFn: () => api.get<ConversationDetail>(`ai/conversations/${id}/`),
    enabled: !!id,
  })

export const useAssistantTools = () =>
  useQuery({ queryKey: aiKeys.tools, queryFn: () => api.get<AssistantTool[]>('ai/tools/') })

export const useAiUsage = (enabled = true) =>
  useQuery({ queryKey: aiKeys.usage, queryFn: () => api.get<Usage>('ai/usage/'), enabled })

export const SUGGESTED_QUESTIONS = [
  'How were sales this month compared with last month?',
  'Which products are running low on stock?',
  'Who owes us money and how much is overdue?',
  'What should I reorder this week?',
  'Forecast sales for the next 4 weeks',
  'What was our profit this year so far?',
]
