import { useQueryClient } from '@tanstack/react-query'
import { Bot, Send, Trash2, User } from 'lucide-react'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { ErrorAlert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Table, Td, Th } from '@/components/ui/table'
import {
  aiKeys,
  SUGGESTED_QUESTIONS,
  useAiUsage,
  useAssistantTools,
  useConversation,
  useConversations,
  type AiMessage,
  type Conversation,
} from '@/features/ai/api'
import { useAuth } from '@/features/auth/useAuth'
import { api } from '@/lib/api'
import { useInvalidatingMutation } from '@/lib/mutation'
import { cn } from '@/lib/utils'

function MessageBubble({ m }: { m: AiMessage }) {
  const mine = m.role === 'user'
  return (
    <div className={cn('flex gap-3', mine && 'flex-row-reverse')}>
      <div className="mt-1 flex size-7 shrink-0 items-center justify-center rounded-full bg-muted">
        {mine ? <User className="size-4" /> : <Bot className="size-4" />}
      </div>
      <div
        className={cn(
          'max-w-[85%] space-y-2 rounded-lg px-3 py-2 text-sm',
          mine ? 'bg-primary text-primary-foreground' : 'border border-border bg-card',
        )}
      >
        {!mine && m.notice && (
          <p role="note" className="rounded bg-muted px-2 py-1 text-xs text-muted-foreground">
            {m.notice}
          </p>
        )}
        <p className="whitespace-pre-wrap">{m.content}</p>
        {!mine && m.sources.length > 0 && (
          <p className="text-xs text-muted-foreground">Sources: {m.sources.join(' · ')}</p>
        )}
        {!mine && m.tool_calls.length > 0 && (
          <details className="text-xs">
            <summary className="cursor-pointer text-muted-foreground">
              Looked up {m.tool_calls.length} report{m.tool_calls.length > 1 ? 's' : ''}
            </summary>
            <ul className="mt-1 space-y-1">
              {m.tool_calls.map((t) => (
                <li key={t.id}>
                  <span className="font-mono">{t.tool}</span>{' '}
                  <Badge tone={t.status === 'ok' ? 'success' : 'danger'}>{t.status}</Badge>{' '}
                  <span className="text-muted-foreground">
                    {Object.keys(t.arguments).length > 0 && JSON.stringify(t.arguments)}
                  </span>
                </li>
              ))}
            </ul>
          </details>
        )}
      </div>
    </div>
  )
}

export function AssistantPage() {
  const { can } = useAuth()
  const qc = useQueryClient()
  const conversations = useConversations()
  const tools = useAssistantTools()
  const [active, setActive] = useState<string | null>(null)
  const convo = useConversation(active)
  const [text, setText] = useState('')
  const [pendingQuestion, setPendingQuestion] = useState<string | null>(null)
  const bottom = useRef<HTMLDivElement>(null)
  const ask = useInvalidatingMutation(
    async (question: string) => {
      let id = active
      if (!id) {
        const c = await api.post<Conversation>('ai/conversations/', {
          title: question.slice(0, 80),
        })
        id = c.id
        setActive(id)
      }
      await api.post<AiMessage>(`ai/conversations/${id}/messages/`, { content: question })
      await qc.invalidateQueries({ queryKey: aiKeys.conversation(id) })
    },
    [aiKeys.conversations, aiKeys.usage],
  )
  const remove = useInvalidatingMutation(
    (id: string) => api.delete(`ai/conversations/${id}/`),
    [aiKeys.conversations],
  )
  useEffect(() => {
    bottom.current?.scrollIntoView?.({ behavior: 'smooth' })
  }, [convo.data?.messages.length, pendingQuestion])

  function send(question: string) {
    const q = question.trim()
    if (!q || ask.isPending) return
    setPendingQuestion(q)
    setText('')
    ask.mutate(q, { onSettled: () => setPendingQuestion(null) })
  }
  function submit(e: FormEvent) {
    e.preventDefault()
    send(text)
  }
  const messages = active ? (convo.data?.messages ?? []) : []
  return (
    <div className="mx-auto grid max-w-7xl gap-5 lg:grid-cols-[16rem_1fr]">
      <aside className="space-y-3">
        <h1 className="text-2xl font-semibold">AI Assistant</h1>
        <Button className="w-full" variant="outline" onClick={() => setActive(null)}>
          New conversation
        </Button>
        <nav aria-label="Conversations" className="space-y-1">
          {conversations.data?.results.map((c) => (
            <div
              key={c.id}
              className={cn(
                'group flex items-center gap-1 rounded px-2 py-1 text-sm',
                c.id === active ? 'bg-muted font-medium' : 'hover:bg-muted/60',
              )}
            >
              <button className="flex-1 truncate text-left" onClick={() => setActive(c.id)}>
                {c.title || 'Untitled'}
              </button>
              <button
                aria-label={`Delete ${c.title}`}
                className="opacity-0 group-hover:opacity-100"
                onClick={() =>
                  remove.mutate(c.id, { onSuccess: () => c.id === active && setActive(null) })
                }
              >
                <Trash2 className="size-3.5" />
              </button>
            </div>
          ))}
        </nav>
        {can('ai.view_usage') && <UsageCard />}
      </aside>
      <section className="flex min-h-[70vh] flex-col rounded-lg border border-border bg-background">
        <div className="flex-1 space-y-4 overflow-y-auto p-4" aria-live="polite">
          {messages.length === 0 && !pendingQuestion && (
            <div className="space-y-4 py-6 text-center">
              <Bot className="mx-auto size-10 text-muted-foreground" />
              <p className="text-sm text-muted-foreground">
                Ask about sales, stock, receivables, payables, profit or forecasts. Answers come
                from your live data, and you only see what your role allows.
              </p>
              <div className="mx-auto flex max-w-2xl flex-wrap justify-center gap-2">
                {SUGGESTED_QUESTIONS.map((q) => (
                  <Button key={q} size="sm" variant="outline" onClick={() => send(q)}>
                    {q}
                  </Button>
                ))}
              </div>
              {tools.data && (
                <p className="text-xs text-muted-foreground">
                  {tools.data.length} data tools available to you.
                </p>
              )}
            </div>
          )}
          {messages.map((m) => (
            <MessageBubble key={m.id} m={m} />
          ))}
          {pendingQuestion && (
            <>
              <MessageBubble
                m={{
                  id: 'pending',
                  role: 'user',
                  content: pendingQuestion,
                  sources: [],
                  tool_calls: [],
                  input_tokens: 0,
                  output_tokens: 0,
                  created_at: '',
                }}
              />
              <p className="pl-10 text-sm text-muted-foreground">Looking at your data…</p>
            </>
          )}
          <div ref={bottom} />
        </div>
        <div className="space-y-2 border-t border-border p-3">
          <ErrorAlert error={ask.error ?? convo.error ?? remove.error} />
          <form onSubmit={submit} className="flex gap-2">
            <Input
              aria-label="Your question"
              placeholder="Ask a question about your business"
              value={text}
              maxLength={2000}
              onChange={(e) => setText(e.target.value)}
            />
            <Button type="submit" disabled={ask.isPending || !text.trim()} aria-label="Send">
              <Send className="size-4" />
            </Button>
          </form>
        </div>
      </section>
    </div>
  )
}

function UsageCard() {
  const usage = useAiUsage()
  const u = usage.data
  if (!u) return null
  const used = u.today_totals.input_tokens + u.today_totals.output_tokens
  return (
    <Card>
      <CardHeader>
        <CardDescription>Assistant use today</CardDescription>
        <CardTitle className="text-lg tabular-nums">{u.today_totals.requests} questions</CardTitle>
      </CardHeader>
      <CardContent className="space-y-2 text-xs">
        <p className="text-muted-foreground">
          {used.toLocaleString()} tokens
          {u.daily_token_quota > 0 &&
            ` of ${u.daily_token_quota.toLocaleString()} for the organization today`}
        </p>
        {u.rows.length > 0 && (
          <Table>
            <thead>
              <tr>
                <Th>User</Th>
                <Th className="text-right">Asks</Th>
              </tr>
            </thead>
            <tbody>
              {u.rows
                .filter((r) => r.day === u.today)
                .map((r) => (
                  <tr key={r.user}>
                    <Td className="truncate">{r.user}</Td>
                    <Td className="text-right tabular-nums">{r.requests}</Td>
                  </tr>
                ))}
            </tbody>
          </Table>
        )}
      </CardContent>
    </Card>
  )
}
