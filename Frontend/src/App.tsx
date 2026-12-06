import React, { useCallback, useEffect, useState } from 'react';
import { DeskPilotAdmin } from './components/DeskPilotAdmin';
import { LoginModal } from './components/LoginModal';
import { StorefrontWebsite } from './components/StorefrontWebsite';
import type {
  AgentPolicyConfig,
  AnalyticsReport,
  AuthUser,
  CompanyPolicy,
  DeskState,
  KnowledgeArticle,
  KnowledgeArticleVersion,
  KnowledgeGap,
  OrderRecord,
  Ticket,
  TicketPriority,
  TicketStatus,
} from './types';

const TOKEN_STORAGE_KEY = 'threadora_deskpilot_token';

export default function App() {
  const [token, setToken] = useState<string | null>(() =>
    localStorage.getItem(TOKEN_STORAGE_KEY)
  );
  const [user, setUser] = useState<AuthUser | null>(null);
  const [state, setState] = useState<DeskState | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [viewMode, setViewMode] = useState<'website' | 'admin'>('website');
  const [loginModalOpen, setLoginModalOpen] = useState(false);
  const [wsConnected, setWsConnected] = useState(false);

  const authHeaders = useCallback(
    (extra?: Record<string, string>): Record<string, string> => {
      const headers: Record<string, string> = { ...(extra ?? {}) };
      if (token) {
        headers.Authorization = `Bearer ${token}`;
      }
      return headers;
    },
    [token]
  );

  const handleSessionExpired = useCallback(() => {
    localStorage.removeItem(TOKEN_STORAGE_KEY);
    setToken(null);
    setUser(null);
    setViewMode('website');
    setLoginModalOpen(true);
  }, []);

  const apiJson = useCallback(
    async <T,>(url: string, init: RequestInit, fallbackError: string): Promise<T> => {
      const res = await fetch(url, {
        ...init,
        headers: authHeaders(init.headers as Record<string, string> | undefined),
      });
      let data: Record<string, unknown> = {};
      try {
        data = (await res.json()) as Record<string, unknown>;
      } catch {
        data = {};
      }
      if (res.status === 401 && token) {
        handleSessionExpired();
        throw new Error('Session expired. Please sign in again.');
      }
      if (!res.ok) {
        const msg =
          (typeof data.detail === 'string' && data.detail) ||
          (typeof data.error === 'string' && data.error) ||
          fallbackError;
        throw new Error(msg);
      }
      return data as T;
    },
    [authHeaders, token, handleSessionExpired]
  );

  const fetchState = useCallback(async () => {
    try {
      setLoadError(null);
      const res = await fetch('/api/state', {
        headers: authHeaders(),
      });
      if (!res.ok) {
        throw new Error(`Server returned ${res.status}`);
      }
      const data = (await res.json()) as {
        user: AuthUser | null;
        state: DeskState;
      };
      if (token && !data.user) {
        handleSessionExpired();
      } else {
        setUser(data.user);
      }
      setState(data.state);
      if (data.user?.role === 'admin') {
        setViewMode('admin');
      } else {
        setViewMode('website');
      }
    } catch (err) {
      setLoadError(
        err instanceof Error ? err.message : 'Failed to load application.'
      );
    } finally {
      setLoading(false);
    }
  }, [authHeaders, token, handleSessionExpired]);

  const refreshStateQuietly = useCallback(async () => {
    try {
      const res = await fetch('/api/state', {
        headers: authHeaders(),
      });
      if (!res.ok) return;
      const data = (await res.json()) as {
        user: AuthUser | null;
        state: DeskState;
      };
      if (token && !data.user) {
        handleSessionExpired();
        return;
      }
      setState(data.state);
    } catch {
      // ignore transient background poll errors
    }
  }, [authHeaders, token, handleSessionExpired]);

  useEffect(() => {
    void fetchState();
  }, [fetchState]);

  useEffect(() => {
    if (!token || !user) return;
    const pollIntervalMs = wsConnected ? 30000 : 5000;
    const timer = window.setInterval(() => {
      void refreshStateQuietly();
    }, pollIntervalMs);
    return () => window.clearInterval(timer);
  }, [token, user, wsConnected, refreshStateQuietly]);

  useEffect(() => {
    if (!token) {
      setWsConnected(false);
      return;
    }

    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${protocol}//${window.location.host}/ws?token=${encodeURIComponent(token)}`;
    let ws: WebSocket | null = null;
    let cancelled = false;
    let reconnectAttempt = 0;
    let reconnectTimer: number | undefined;
    let debounceTimer: number | undefined;

    const scheduleRefresh = () => {
      if (debounceTimer !== undefined) {
        window.clearTimeout(debounceTimer);
      }
      debounceTimer = window.setTimeout(() => {
        void refreshStateQuietly();
      }, 300);
    };

    const connect = () => {
      if (cancelled) return;
      try {
        ws = new WebSocket(wsUrl);
        ws.onopen = () => {
          if (cancelled) return;
          setWsConnected(true);
          reconnectAttempt = 0;
        };
        ws.onmessage = (evt) => {
          if (cancelled || evt.data === 'pong') return;
          scheduleRefresh();
        };
        ws.onclose = () => {
          setWsConnected(false);
          if (cancelled) return;
          const delay = Math.min(30000, 1000 * Math.pow(2, reconnectAttempt));
          reconnectAttempt += 1;
          reconnectTimer = window.setTimeout(connect, delay);
        };
        ws.onerror = () => {
          ws?.close();
        };
      } catch {
        setWsConnected(false);
      }
    };

    connect();

    return () => {
      cancelled = true;
      setWsConnected(false);
      if (reconnectTimer !== undefined) window.clearTimeout(reconnectTimer);
      if (debounceTimer !== undefined) window.clearTimeout(debounceTimer);
      if (ws) {
        ws.onclose = null;
        ws.close();
      }
    };
  }, [token, refreshStateQuietly]);

  const handleLoginSuccess = (
    nextToken: string,
    nextUser: AuthUser,
    nextState: DeskState
  ) => {
    localStorage.setItem(TOKEN_STORAGE_KEY, nextToken);
    setToken(nextToken);
    setUser(nextUser);
    setState(nextState);
    setViewMode(nextUser.role === 'admin' ? 'admin' : 'website');
  };

  const handleLogoutAndSwitch = () => {
    localStorage.removeItem(TOKEN_STORAGE_KEY);
    setToken(null);
    setUser(null);
    setViewMode('website');
    setLoginModalOpen(true);
  };

  const handlePlaceOrder = async (
    items: Array<{ productId: string; size: string; quantity: number }>
  ): Promise<OrderRecord> => {
    const data = await apiJson<{ order?: OrderRecord; state?: DeskState }>(
      '/api/orders',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ items }),
      },
      'Failed to place order.'
    );
    if (!data.order || !data.state) {
      throw new Error('Failed to place order.');
    }
    setState(data.state);
    return data.order;
  };

  const handleCreateTicket = async (payload: {
    subject: string;
    message: string;
    orderId?: string;
    topic?: string;
  }): Promise<{ ticket: Ticket; agentWarning?: string }> => {
    const data = await apiJson<{
      ticket?: Ticket;
      state?: DeskState;
      agentWarning?: string;
    }>(
      '/api/tickets',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
      'Failed to submit support message.'
    );
    if (!data.ticket || !data.state) {
      throw new Error('Failed to submit support message.');
    }
    setState(data.state);
    return { ticket: data.ticket, agentWarning: data.agentWarning };
  };

  const handleSendCustomerReply = async (
    ticketId: string,
    body: string
  ): Promise<{ ticket: Ticket; agentWarning?: string }> => {
    const data = await apiJson<{
      ticket?: Ticket;
      state?: DeskState;
      agentWarning?: string;
    }>(
      `/api/tickets/${ticketId}/reply`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ body }),
      },
      'Failed to send reply.'
    );
    if (!data.ticket || !data.state) {
      throw new Error('Failed to send reply.');
    }
    setState(data.state);
    return { ticket: data.ticket, agentWarning: data.agentWarning };
  };

  const handleRequestHumanAssistance = async (
    ticketId: string,
    reason?: string
  ): Promise<Ticket> => {
    const data = await apiJson<{ ticket?: Ticket; state?: DeskState }>(
      `/api/tickets/${ticketId}/request-human`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ reason }),
      },
      'Failed to request human assistance.'
    );
    if (!data.ticket || !data.state) {
      throw new Error('Failed to request human assistance.');
    }
    setState(data.state);
    return data.ticket;
  };

  // Admin handlers
  const handleUpdatePolicy = async (patch: Partial<AgentPolicyConfig>) => {
    const data = await apiJson<{ state?: DeskState }>(
      '/api/policy',
      {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(patch),
      },
      'Failed to update automation policy.'
    );
    if (data.state) setState(data.state);
  };

  const handleRunAiOnTicket = async (
    ticketId: string,
    mode: 'auto' | 'draft' | 'send'
  ) => {
    const data = await apiJson<{ state?: DeskState }>(
      `/api/tickets/${ticketId}/run-ai`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mode }),
      },
      'Gemini agent failed.'
    );
    if (data.state) setState(data.state);
  };

  const handleApproveSuggested = async (
    ticketId: string,
    editedBody?: string
  ) => {
    const data = await apiJson<{ state?: DeskState }>(
      `/api/tickets/${ticketId}/approve-suggested`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ editedBody }),
      },
      'Failed to send reply.'
    );
    if (data.state) setState(data.state);
  };

  const handleApprovalDecision = async (
    ticketId: string,
    decision: 'approve' | 'decline'
  ) => {
    const data = await apiJson<{ state?: DeskState }>(
      `/api/tickets/${ticketId}/approval`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ decision }),
      },
      'Failed to process approval decision.'
    );
    if (data.state) setState(data.state);
  };

  const handleSendAdminReply = async (ticketId: string, body: string) => {
    const data = await apiJson<{ state?: DeskState }>(
      `/api/tickets/${ticketId}/reply`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ body }),
      },
      'Failed to send reply.'
    );
    if (data.state) setState(data.state);
  };

  const handleUpdateTicket = async (
    ticketId: string,
    patch: {
      status?: TicketStatus;
      priority?: TicketPriority;
      topic?: string;
      aiPausedForHuman?: boolean;
    }
  ) => {
    const data = await apiJson<{ state?: DeskState }>(
      `/api/tickets/${ticketId}`,
      {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(patch),
      },
      'Failed to update ticket.'
    );
    if (data.state) setState(data.state);
  };

  const handleAutoTriageOpen = async (): Promise<number> => {
    const data = await apiJson<{ processedCount?: number; state?: DeskState }>(
      '/api/tickets/auto-triage',
      { method: 'POST' },
      'Auto-triage failed.'
    );
    if (data.state) setState(data.state);
    return data.processedCount ?? 0;
  };

  const handleAnalyzeSentiment = async (ticketId: string) => {
    const data = await apiJson<{ state?: DeskState }>(
      `/api/tickets/${ticketId}/analyze-sentiment`,
      { method: 'POST' },
      'Sentiment analysis failed.'
    );
    if (data.state) setState(data.state);
  };

  const handleCreateKb = async (
    article: Omit<KnowledgeArticle, 'id' | 'updatedAt'>
  ) => {
    const data = await apiJson<{ state?: DeskState }>(
      '/api/kb',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(article),
      },
      'Failed to create knowledge rule.'
    );
    if (data.state) setState(data.state);
  };

  const handleUpdateKb = async (
    id: string,
    patch: Partial<Omit<KnowledgeArticle, 'id' | 'updatedAt'>>
  ) => {
    const data = await apiJson<{ state?: DeskState }>(
      `/api/kb/${id}`,
      {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(patch),
      },
      'Failed to update knowledge rule.'
    );
    if (data.state) setState(data.state);
  };

  const handleDeleteKb = async (id: string) => {
    const data = await apiJson<{ state?: DeskState }>(
      `/api/kb/${id}`,
      { method: 'DELETE' },
      'Failed to delete knowledge rule.'
    );
    if (data.state) setState(data.state);
  };

  const handleUploadKbPdf = async (payload: {
    fileName: string;
    pdfBase64: string;
    title?: string;
    category?: KnowledgeArticle['category'];
  }): Promise<KnowledgeArticle> => {
    const data = await apiJson<{ article?: KnowledgeArticle; state?: DeskState }>(
      '/api/kb/upload-pdf',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
      'Failed to read PDF policy.'
    );
    if (!data.article || !data.state) {
      throw new Error('Failed to read PDF policy.');
    }
    setState(data.state);
    return data.article;
  };

  const handleDownloadKbPdf = async (id: string, fileName?: string) => {
    const res = await fetch(`/api/kb/${id}/pdf`, {
      headers: authHeaders(),
    });
    if (!res.ok) {
      throw new Error('Could not retrieve PDF file.');
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = fileName || 'store-policy.pdf';
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  const handleCreateCompanyPolicy = async (
    policyDoc: Omit<CompanyPolicy, 'id' | 'updatedAt'>
  ) => {
    const data = await apiJson<{ state?: DeskState }>(
      '/api/company-policies',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(policyDoc),
      },
      'Failed to add company policy.'
    );
    if (data.state) setState(data.state);
  };

  const handleUpdateCompanyPolicy = async (
    id: string,
    patch: Partial<Omit<CompanyPolicy, 'id' | 'updatedAt'>>
  ) => {
    const data = await apiJson<{ state?: DeskState }>(
      `/api/company-policies/${id}`,
      {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(patch),
      },
      'Failed to update company policy.'
    );
    if (data.state) setState(data.state);
  };

  const handleDeleteCompanyPolicy = async (id: string) => {
    const data = await apiJson<{ state?: DeskState }>(
      `/api/company-policies/${id}`,
      { method: 'DELETE' },
      'Failed to delete company policy.'
    );
    if (data.state) setState(data.state);
  };

  const handleMarkNotificationRead = async (id: string) => {
    const data = await apiJson<{ state?: DeskState }>(
      `/api/notifications/${id}/read`,
      { method: 'POST' },
      'Failed to update notification.'
    );
    if (data.state) setState(data.state);
  };

  const handleMarkAllNotificationsRead = async () => {
    const data = await apiJson<{ state?: DeskState }>(
      '/api/notifications/read-all',
      { method: 'POST' },
      'Failed to clear notifications.'
    );
    if (data.state) setState(data.state);
  };

  const handleResetDemo = async () => {
    const data = await apiJson<{ state?: DeskState }>(
      '/api/reset-demo',
      { method: 'POST' },
      'Failed to reset demo data.'
    );
    if (data.state) setState(data.state);
  };

  const handleSubmitCsat = async (
    ticketId: string,
    score: number,
    comment?: string
  ) => {
    const data = await apiJson<{ state?: DeskState }>(
      `/api/tickets/${ticketId}/csat`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ score, comment }),
      },
      'Failed to submit rating.'
    );
    if (data.state) setState(data.state);
  };

  const handleFetchAnalytics = useCallback(
    async (range: 'today' | '7d' | '30d'): Promise<AnalyticsReport> => {
      return apiJson<AnalyticsReport>(
        `/api/analytics?range=${range}`,
        {},
        'Failed to load analytics.'
      );
    },
    [apiJson]
  );

  const handleFetchKbGaps = useCallback(async (): Promise<KnowledgeGap[]> => {
    const data = await apiJson<{ gaps?: KnowledgeGap[] }>(
      '/api/kb/gaps',
      {},
      'Failed to load unanswered questions.'
    );
    return data.gaps ?? [];
  }, [apiJson]);

  const handleDismissKbGap = async (gapId: string) => {
    await apiJson(
      `/api/kb/gaps/${gapId}/dismiss`,
      { method: 'POST' },
      'Failed to dismiss question.'
    );
  };

  const handleFetchKbVersions = useCallback(
    async (
      articleId: string
    ): Promise<{ currentVersion: number; versions: KnowledgeArticleVersion[] }> => {
      const data = await apiJson<{
        currentVersion?: number;
        versions?: KnowledgeArticleVersion[];
      }>(
        `/api/kb/${articleId}/versions`,
        {},
        'Failed to load article history.'
      );
      return {
        currentVersion: data.currentVersion ?? 1,
        versions: data.versions ?? [],
      };
    },
    [apiJson]
  );

  const handleRollbackKbVersion = async (
    articleId: string,
    version: number
  ): Promise<KnowledgeArticleVersion[]> => {
    const data = await apiJson<{
      versions?: KnowledgeArticleVersion[];
      state?: DeskState;
    }>(
      `/api/kb/${articleId}/rollback/${version}`,
      { method: 'POST' },
      'Failed to restore article version.'
    );
    if (data.state) setState(data.state);
    return data.versions ?? [];
  };

  if (loading) {
    return (
      <div className="min-h-screen bg-[#FAF9F6] flex items-center justify-center text-sm text-stone-500">
        Loading Threadora...
      </div>
    );
  }

  if (loadError || !state) {
    return (
      <div className="min-h-screen bg-[#FAF9F6] flex items-center justify-center p-6">
        <div className="bg-white border border-stone-200 rounded-xl p-6 max-w-md w-full space-y-3">
          <h1 className="font-display text-lg font-semibold text-stone-900">
            Connection Issue
          </h1>
          <p className="text-sm text-stone-600">{loadError}</p>
          <button
            type="button"
            onClick={() => void fetchState()}
            className="px-4 py-2 text-xs font-medium text-white bg-stone-900 rounded-lg"
          >
            Retry
          </button>
        </div>
      </div>
    );
  }

  return (
    <>
      {user?.role === 'admin' && viewMode === 'admin' ? (
        <DeskPilotAdmin
          user={user}
          state={state}
          onViewWebsite={() => setViewMode('website')}
          onSwitchAccount={handleLogoutAndSwitch}
          onRefreshState={fetchState}
          onResetDemo={handleResetDemo}
          onUpdatePolicy={handleUpdatePolicy}
          onRunAiOnTicket={handleRunAiOnTicket}
          onApproveSuggested={handleApproveSuggested}
          onApprovalDecision={handleApprovalDecision}
          onSendAdminReply={handleSendAdminReply}
          onUpdateTicket={handleUpdateTicket}
          onAutoTriageOpen={handleAutoTriageOpen}
          onAnalyzeSentiment={handleAnalyzeSentiment}
          onCreateKb={handleCreateKb}
          onUpdateKb={handleUpdateKb}
          onDeleteKb={handleDeleteKb}
          onUploadKbPdf={handleUploadKbPdf}
          onDownloadKbPdf={handleDownloadKbPdf}
          onCreateCompanyPolicy={handleCreateCompanyPolicy}
          onUpdateCompanyPolicy={handleUpdateCompanyPolicy}
          onDeleteCompanyPolicy={handleDeleteCompanyPolicy}
          onMarkNotificationRead={handleMarkNotificationRead}
          onMarkAllNotificationsRead={handleMarkAllNotificationsRead}
          onFetchAnalytics={handleFetchAnalytics}
          onFetchKbGaps={handleFetchKbGaps}
          onDismissKbGap={handleDismissKbGap}
          onFetchKbVersions={handleFetchKbVersions}
          onRollbackKbVersion={handleRollbackKbVersion}
        />
      ) : (
        <StorefrontWebsite
          user={user}
          state={state}
          onOpenLogin={() => setLoginModalOpen(true)}
          onLogout={handleLogoutAndSwitch}
          onOpenAdminDesk={
            user?.role === 'admin' ? () => setViewMode('admin') : undefined
          }
          onPlaceOrder={handlePlaceOrder}
          onCreateTicket={handleCreateTicket}
          onSendTicketReply={handleSendCustomerReply}
          onRequestHumanAssistance={handleRequestHumanAssistance}
          onSubmitCsat={handleSubmitCsat}
        />
      )}

      <LoginModal
        isOpen={loginModalOpen}
        onClose={() => setLoginModalOpen(false)}
        onSuccess={handleLoginSuccess}
      />
    </>
  );
}
