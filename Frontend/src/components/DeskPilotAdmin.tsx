import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  BarChart3,
  Bell,
  Check,
  ChevronDown,
  ChevronRight,
  Download,
  ExternalLink,
  FileText,
  HelpCircle,
  History,
  Loader2,
  LogOut,
  MessageSquare,
  Package,
  Pencil,
  Plus,
  RotateCcw,
  Search,
  Send,
  ShieldCheck,
  Sliders,
  Sparkles,
  Star,
  Trash2,
  Upload,
} from 'lucide-react';
import type {
  AgentPolicyConfig,
  AnalyticsReport,
  AuthUser,
  CompanyPolicy,
  DeskState,
  KnowledgeArticle,
  KnowledgeArticleVersion,
  KnowledgeGap,
  TicketPriority,
  TicketStatus,
} from '../types';

type AdminTab = 'inbox' | 'analytics' | 'policies' | 'automation' | 'orders';

interface DeskPilotAdminProps {
  user: AuthUser;
  state: DeskState;
  onViewWebsite: () => void;
  onSwitchAccount: () => void;
  onRefreshState: () => Promise<void>;
  onResetDemo: () => Promise<void>;
  onUpdatePolicy: (patch: Partial<AgentPolicyConfig>) => Promise<void>;
  onRunAiOnTicket: (
    ticketId: string,
    mode: 'auto' | 'draft' | 'send'
  ) => Promise<void>;
  onApproveSuggested: (ticketId: string, editedBody?: string) => Promise<void>;
  onApprovalDecision: (
    ticketId: string,
    decision: 'approve' | 'decline'
  ) => Promise<void>;
  onSendAdminReply: (ticketId: string, body: string) => Promise<void>;
  onUpdateTicket: (
    ticketId: string,
    patch: {
      status?: TicketStatus;
      priority?: TicketPriority;
      topic?: string;
      aiPausedForHuman?: boolean;
    }
  ) => Promise<void>;
  onAutoTriageOpen: () => Promise<number>;
  onAnalyzeSentiment: (ticketId: string) => Promise<void>;
  onCreateKb: (
    article: Omit<KnowledgeArticle, 'id' | 'updatedAt'>
  ) => Promise<void>;
  onUpdateKb: (
    id: string,
    patch: Partial<Omit<KnowledgeArticle, 'id' | 'updatedAt'>>
  ) => Promise<void>;
  onDeleteKb: (id: string) => Promise<void>;
  onUploadKbPdf: (payload: {
    fileName: string;
    pdfBase64: string;
    title?: string;
    category?: KnowledgeArticle['category'];
  }) => Promise<KnowledgeArticle>;
  onDownloadKbPdf: (id: string, fileName?: string) => Promise<void>;
  onCreateCompanyPolicy: (
    policyDoc: Omit<CompanyPolicy, 'id' | 'updatedAt'>
  ) => Promise<void>;
  onUpdateCompanyPolicy: (
    id: string,
    patch: Partial<Omit<CompanyPolicy, 'id' | 'updatedAt'>>
  ) => Promise<void>;
  onDeleteCompanyPolicy: (id: string) => Promise<void>;
  onMarkNotificationRead: (id: string) => Promise<void>;
  onMarkAllNotificationsRead: () => Promise<void>;
  onFetchAnalytics?: (range: 'today' | '7d' | '30d') => Promise<AnalyticsReport>;
  onFetchKbGaps?: () => Promise<KnowledgeGap[]>;
  onDismissKbGap?: (gapId: string) => Promise<void>;
  onFetchKbVersions?: (
    articleId: string
  ) => Promise<{ currentVersion: number; versions: KnowledgeArticleVersion[] }>;
  onRollbackKbVersion?: (
    articleId: string,
    version: number
  ) => Promise<KnowledgeArticleVersion[]>;
}

function formatInr(amount: number): string {
  return `₹${amount.toLocaleString('en-IN')}`;
}

function formatTimeOnly(iso: string): string {
  try {
    return new Date(iso).toLocaleTimeString('en-US', {
      hour: '2-digit',
      minute: '2-digit',
    });
  } catch {
    return iso;
  }
}

function getInitials(name: string): string {
  const parts = name.trim().split(/\s+/);
  if (parts.length >= 2) {
    return `${parts[0][0]}${parts[1][0]}`.toUpperCase();
  }
  return name.slice(0, 2).toUpperCase();
}

function shortCustomerName(name: string): string {
  const parts = name.trim().split(/\s+/);
  if (parts.length >= 2) return `${parts[0]} ${parts[1][0]}.`;
  return name;
}

function formatSlaCountdown(status: string, slaDueAt?: string, fallbackLabel?: string): string {
  if (status === 'Resolved') return 'Resolved';
  if (!slaDueAt) return fallbackLabel || 'Normal';
  const target = new Date(slaDueAt).getTime();
  if (isNaN(target)) return fallbackLabel || 'Normal';
  const diff = target - Date.now();
  const totalSec = Math.floor(diff / 1000);
  if (totalSec < 0) {
    const pastSec = Math.abs(totalSec);
    const h = Math.floor(pastSec / 3600);
    const m = Math.floor((pastSec % 3600) / 60);
    if (h > 0) return `breached ${h}h ${m}m ago`;
    if (m > 0) return `breached ${m}m ago`;
    return 'breached just now';
  }
  const h = Math.floor(totalSec / 3600);
  const m = Math.floor((totalSec % 3600) / 60);
  if (h > 0) return `in ${h}h ${m}m`;
  if (m > 0) return `in ${m}m`;
  return 'due now';
}

export const DeskPilotAdmin: React.FC<DeskPilotAdminProps> = ({
  user,
  state,
  onViewWebsite,
  onSwitchAccount,
  onResetDemo,
  onUpdatePolicy,
  onRunAiOnTicket,
  onApproveSuggested,
  onApprovalDecision,
  onSendAdminReply,
  onUpdateTicket,
  onAutoTriageOpen,
  onAnalyzeSentiment,
  onCreateKb,
  onUpdateKb,
  onDeleteKb,
  onUploadKbPdf,
  onDownloadKbPdf,
  onCreateCompanyPolicy,
  onUpdateCompanyPolicy,
  onDeleteCompanyPolicy,
  onMarkNotificationRead,
  onMarkAllNotificationsRead,
  onFetchAnalytics,
  onFetchKbGaps,
  onDismissKbGap,
  onFetchKbVersions,
  onRollbackKbVersion,
}) => {
  const [activeTab, setActiveTab] = useState<AdminTab>('inbox');
  const [searchQuery, setSearchQuery] = useState('');
  const [sortMode, setSortMode] = useState<'sentiment' | 'recent'>('sentiment');
  const [selectedTicketId, setSelectedTicketId] = useState<string | null>(
    state.tickets[0]?.id ?? null
  );
  const [adminReply, setAdminReply] = useState('');
  const [sendingReply, setSendingReply] = useState(false);
  const [runningAiId, setRunningAiId] = useState<string | null>(null);
  const [scoringSentimentId, setScoringSentimentId] = useState<string | null>(null);
  const [triagingAll, setTriagingAll] = useState(false);
  const [resettingDemo, setResettingDemo] = useState(false);
  const [slaTick, setSlaTick] = useState(0);

  useEffect(() => {
    const timer = setInterval(() => setSlaTick((t) => t + 1), 30000);
    return () => clearInterval(timer);
  }, []);
  const [editingSuggested, setEditingSuggested] = useState(false);
  const [suggestedDraft, setSuggestedDraft] = useState('');
  const [editingTicketMeta, setEditingTicketMeta] = useState(false);
  const [showProfileDrawer, setShowProfileDrawer] = useState(false);
  const [traceExpanded, setTraceExpanded] = useState(false);
  const [adminError, setAdminError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Urgent & critical notifications UI state
  const [alertsOpen, setAlertsOpen] = useState(false);
  const seenNotificationIdsRef = useRef<Set<string>>(
    new Set(state.notifications.map((n) => n.id))
  );

  // Automation form local state
  const [policyForm, setPolicyForm] = useState<AgentPolicyConfig>(state.policy);
  const [savingPolicy, setSavingPolicy] = useState(false);

  // Unified Policies & Knowledge Base local state
  const [policyFilter, setPolicyFilter] = useState<'all' | 'company' | 'kb'>('all');
  const [policySearch, setPolicySearch] = useState('');
  const [createPolicyMode, setCreatePolicyMode] = useState<'company' | 'kb'>('company');
  const [newPolicyTitle, setNewPolicyTitle] = useState('');
  const [newPolicySummary, setNewPolicySummary] = useState('');
  const [newPolicyContent, setNewPolicyContent] = useState('');
  const [newPolicyEnabled, setNewPolicyEnabled] = useState(true);
  const [savingCompanyPolicy, setSavingCompanyPolicy] = useState(false);
  const [editingPolicyId, setEditingPolicyId] = useState<string | null>(null);
  const [editPolicyTitle, setEditPolicyTitle] = useState('');
  const [editPolicySummary, setEditPolicySummary] = useState('');
  const [editPolicyContent, setEditPolicyContent] = useState('');

  // KB & PDF rule local state
  const [kbTitle, setKbTitle] = useState('');
  const [kbCategory, setKbCategory] =
    useState<KnowledgeArticle['category']>('Orders & Shipping');
  const [kbContent, setKbContent] = useState('');
  const [editingKbId, setEditingKbId] = useState<string | null>(null);
  const [editKbTitle, setEditKbTitle] = useState('');
  const [editKbCategory, setEditKbCategory] =
    useState<KnowledgeArticle['category']>('Orders & Shipping');
  const [editKbContent, setEditKbContent] = useState('');
  const [pdfFile, setPdfFile] = useState<File | null>(null);
  const [pdfTitleHint, setPdfTitleHint] = useState('');
  const [pdfCategoryHint, setPdfCategoryHint] = useState<
    '' | KnowledgeArticle['category']
  >('');
  const [uploadingPdf, setUploadingPdf] = useState(false);
  const [pdfUploadError, setPdfUploadError] = useState<string | null>(null);
  const pdfInputRef = useRef<HTMLInputElement | null>(null);

  // Analytics tab state
  const [analyticsRange, setAnalyticsRange] = useState<'today' | '7d' | '30d'>('7d');
  const [analyticsData, setAnalyticsData] = useState<AnalyticsReport | null>(null);
  const [loadingAnalytics, setLoadingAnalytics] = useState(false);

  // Knowledge gaps & KB version history state
  const [kbGaps, setKbGaps] = useState<KnowledgeGap[]>([]);
  const [loadingGaps, setLoadingGaps] = useState(false);
  const [openVersionsKbId, setOpenVersionsKbId] = useState<string | null>(null);
  const [kbVersionsMap, setKbVersionsMap] = useState<Record<string, KnowledgeArticleVersion[]>>({});
  const [loadingVersionsId, setLoadingVersionsId] = useState<string | null>(null);
  const [rollingBackVersion, setRollingBackVersion] = useState<string | null>(null);
  const kbTitleInputRef = useRef<HTMLInputElement | null>(null);

  const loadAnalytics = async (range: 'today' | '7d' | '30d' = analyticsRange) => {
    if (!onFetchAnalytics) return;
    setLoadingAnalytics(true);
    try {
      const report = await onFetchAnalytics(range);
      setAnalyticsData(report);
    } catch (err) {
      setAdminError(err instanceof Error ? err.message : 'Failed to load analytics.');
    } finally {
      setLoadingAnalytics(false);
    }
  };

  const loadKbGaps = async () => {
    if (!onFetchKbGaps) return;
    setLoadingGaps(true);
    try {
      const list = await onFetchKbGaps();
      setKbGaps(list);
    } catch (err) {
      setAdminError(err instanceof Error ? err.message : 'Failed to load unanswered questions.');
    } finally {
      setLoadingGaps(false);
    }
  };

  useEffect(() => {
    if (activeTab === 'analytics') {
      void loadAnalytics(analyticsRange);
    } else if (activeTab === 'policies') {
      void loadKbGaps();
    }
  }, [activeTab, analyticsRange]);

  useEffect(() => {
    setPolicyForm(state.policy);
  }, [state.policy]);

  const unreadNotifications = useMemo(
    () => state.notifications.filter((n) => !n.read),
    [state.notifications]
  );

  useEffect(() => {
    for (const n of unreadNotifications) {
      if (!seenNotificationIdsRef.current.has(n.id)) {
        seenNotificationIdsRef.current.add(n.id);
        if (
          typeof window !== 'undefined' &&
          'Notification' in window &&
          window.Notification.permission === 'granted'
        ) {
          new window.Notification(`DeskPilot ${n.severity.toUpperCase()}: ${n.title}`, {
            body: `${n.customerName} (${n.ticketId}) — ${n.reason}`,
          });
        }
      }
    }
  }, [unreadNotifications]);

  const filteredTickets = useMemo(() => {
    const q = searchQuery.toLowerCase().trim();
    if (!q) return state.tickets;
    return state.tickets.filter(
      (t) =>
        t.id.toLowerCase().includes(q) ||
        t.customerName.toLowerCase().includes(q) ||
        t.subject.toLowerCase().includes(q) ||
        t.topic.toLowerCase().includes(q)
    );
  }, [state.tickets, searchQuery]);

  const openTickets = useMemo(() => {
    const list = filteredTickets.filter((t) => t.status !== 'Resolved');
    if (sortMode === 'sentiment') {
      return [...list].sort(
        (a, b) => (a.sentimentScore ?? 50) - (b.sentimentScore ?? 50)
      );
    }
    // Default sort: breached first, then least SLA time remaining
    const now = Date.now();
    return [...list].sort((a, b) => {
      const timeA = a.slaDueAt ? new Date(a.slaDueAt).getTime() : now + 86400000;
      const timeB = b.slaDueAt ? new Date(b.slaDueAt).getTime() : now + 86400000;
      const diffA = timeA - now;
      const diffB = timeB - now;
      const breachedA = diffA < 0;
      const breachedB = diffB < 0;

      if (breachedA && !breachedB) return -1;
      if (!breachedA && breachedB) return 1;
      return diffA - diffB;
    });
  }, [filteredTickets, sortMode, slaTick]);

  const resolvedTickets = filteredTickets.filter((t) => t.status === 'Resolved');

  const activeTicket =
    state.tickets.find((t) => t.id === selectedTicketId) ??
    openTickets[0] ??
    state.tickets[0] ??
    null;

  const activeCustomer = activeTicket
    ? state.customers.find((c) => c.id === activeTicket.customerId)
    : undefined;

  useEffect(() => {
    setEditingSuggested(false);
    setSuggestedDraft(activeTicket?.aiSuggestedReply ?? '');
    setEditingTicketMeta(false);
    setShowProfileDrawer(false);
  }, [activeTicket?.id, activeTicket?.aiSuggestedReply]);

  const handleToggleAutoDeploy = async () => {
    const next = !state.policy.autoDeployEnabled;
    await onUpdatePolicy({ autoDeployEnabled: next });
    setNotice(
      next
        ? 'Automated Gemini responses deployed live to customer storefront.'
        : 'Switched to Review Mode — Gemini will draft suggested replies for approval.'
    );
    setTimeout(() => setNotice(null), 4000);
  };

  const handleRunAi = async (
    ticketId: string,
    mode: 'auto' | 'draft' | 'send'
  ) => {
    setRunningAiId(ticketId);
    setAdminError(null);
    try {
      await onRunAiOnTicket(ticketId, mode);
    } catch (err) {
      setAdminError(
        err instanceof Error ? err.message : 'Failed to run Gemini agent.'
      );
    } finally {
      setRunningAiId(null);
    }
  };

  const handleApproveAndSend = async () => {
    if (!activeTicket) return;
    setSendingReply(true);
    setAdminError(null);
    try {
      const hasCustomDraft =
        editingSuggested ||
        suggestedDraft.trim() !== (activeTicket.aiSuggestedReply ?? '').trim();
      await onApproveSuggested(
        activeTicket.id,
        hasCustomDraft ? suggestedDraft : undefined
      );
      setEditingSuggested(false);
    } catch (err) {
      setAdminError(err instanceof Error ? err.message : 'Send failed.');
    } finally {
      setSendingReply(false);
    }
  };

  const handleSendHumanReply = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeTicket || !adminReply.trim() || sendingReply) return;
    setSendingReply(true);
    setAdminError(null);
    try {
      await onSendAdminReply(activeTicket.id, adminReply.trim());
      setAdminReply('');
    } catch (err) {
      setAdminError(
        err instanceof Error ? err.message : 'Failed to send reply.'
      );
    } finally {
      setSendingReply(false);
    }
  };

  const handleAutoTriageAll = async () => {
    setTriagingAll(true);
    setAdminError(null);
    try {
      const count = await onAutoTriageOpen();
      setNotice(`DeskPilot AI processed ${count} open ticket(s).`);
      setTimeout(() => setNotice(null), 4000);
    } catch (err) {
      setAdminError(err instanceof Error ? err.message : 'Auto-triage failed.');
    } finally {
      setTriagingAll(false);
    }
  };

  const handleAnalyzeSentiment = async (ticketId: string) => {
    setScoringSentimentId(ticketId);
    setAdminError(null);
    try {
      await onAnalyzeSentiment(ticketId);
    } catch (err) {
      setAdminError(
        err instanceof Error ? err.message : 'Sentiment scoring failed.'
      );
    } finally {
      setScoringSentimentId(null);
    }
  };

  const handleSavePolicyForm = async (e: React.FormEvent) => {
    e.preventDefault();
    if (savingPolicy) return;
    setSavingPolicy(true);
    setAdminError(null);
    try {
      await onUpdatePolicy(policyForm);
      setNotice('Automation rules saved.');
      setTimeout(() => setNotice(null), 3000);
    } catch (err) {
      setAdminError(
        err instanceof Error ? err.message : 'Failed to save automation policy.'
      );
    } finally {
      setSavingPolicy(false);
    }
  };

  const handleCreateKbSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!kbTitle.trim() || !kbContent.trim()) return;
    setAdminError(null);
    try {
      await onCreateKb({
        title: kbTitle,
        category: kbCategory,
        summary: kbTitle,
        content: kbContent,
      });
      setKbTitle('');
      setKbContent('');
      await loadKbGaps();
      setNotice('Knowledge rule added and open knowledge gaps re-checked.');
      setTimeout(() => setNotice(null), 3500);
    } catch (err) {
      setAdminError(
        err instanceof Error ? err.message : 'Failed to create knowledge rule.'
      );
    }
  };

  const handleUploadPdfSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!pdfFile) {
      setPdfUploadError('Select a PDF file first.');
      return;
    }
    if (pdfFile.size > 10 * 1024 * 1024) {
      setPdfUploadError('PDF exceeds the 10 MB size limit.');
      return;
    }
    setUploadingPdf(true);
    setPdfUploadError(null);
    setAdminError(null);
    try {
      const pdfBase64 = await new Promise<string>((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => {
          const result = typeof reader.result === 'string' ? reader.result : '';
          const commaIndex = result.indexOf(',');
          const raw = commaIndex >= 0 ? result.slice(commaIndex + 1) : result;
          if (!raw) {
            reject(new Error('Could not read PDF file contents.'));
            return;
          }
          resolve(raw);
        };
        reader.onerror = () =>
          reject(new Error('Failed to read selected PDF file.'));
        reader.readAsDataURL(pdfFile);
      });

      const uploaded = await onUploadKbPdf({
        fileName: pdfFile.name,
        pdfBase64,
        title: pdfTitleHint.trim() || undefined,
        category: pdfCategoryHint || undefined,
      });

      setPdfFile(null);
      setPdfTitleHint('');
      setPdfCategoryHint('');
      if (pdfInputRef.current) {
        pdfInputRef.current.value = '';
      }
      setNotice(
        `Gemini read "${uploaded.pdfFileName || uploaded.title}" (v${uploaded.version ?? 1}) and activated it in the Store Policy Knowledge Base.`
      );
      setTimeout(() => setNotice(null), 5000);
      await loadKbGaps();
      if (openVersionsKbId === uploaded.id && onFetchKbVersions) {
        const vRes = await onFetchKbVersions(uploaded.id);
        setKbVersionsMap((prev) => ({ ...prev, [uploaded.id]: vRes.versions }));
      }
    } catch (err) {
      setPdfUploadError(
        err instanceof Error ? err.message : 'Failed to upload and read PDF.'
      );
    } finally {
      setUploadingPdf(false);
    }
  };

  const handleDownloadPdf = async (id: string, fileName?: string) => {
    setPdfUploadError(null);
    try {
      await onDownloadKbPdf(id, fileName);
    } catch (err) {
      setPdfUploadError(
        err instanceof Error ? err.message : 'Failed to download stored PDF.'
      );
    }
  };

  const handleCreateCompanyPolicySubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newPolicyTitle.trim() || !newPolicyContent.trim()) return;
    setSavingCompanyPolicy(true);
    setAdminError(null);
    try {
      await onCreateCompanyPolicy({
        title: newPolicyTitle.trim(),
        summary: newPolicySummary.trim() || newPolicyTitle.trim(),
        content: newPolicyContent.trim(),
        enabledForAutomation: newPolicyEnabled,
      });
      setNewPolicyTitle('');
      setNewPolicySummary('');
      setNewPolicyContent('');
      setNewPolicyEnabled(true);
      setNotice('Company policy added to the automated DeskPilot system.');
      setTimeout(() => setNotice(null), 3500);
    } catch (err) {
      setAdminError(
        err instanceof Error ? err.message : 'Failed to create company policy.'
      );
    } finally {
      setSavingCompanyPolicy(false);
    }
  };

  const handleStartEditKb = (article: KnowledgeArticle) => {
    setEditingKbId(article.id);
    setEditKbTitle(article.title);
    setEditKbCategory(article.category);
    setEditKbContent(article.content);
  };

  const handleSaveEditKb = async (id: string) => {
    if (!editKbTitle.trim() || !editKbContent.trim()) return;
    await onUpdateKb(id, {
      title: editKbTitle.trim(),
      category: editKbCategory,
      content: editKbContent.trim(),
    });
    setEditingKbId(null);
    setNotice('Policy knowledge rule updated for DeskPilot AI.');
    setTimeout(() => setNotice(null), 3000);
    await loadKbGaps();
    if (openVersionsKbId === id && onFetchKbVersions) {
      const vRes = await onFetchKbVersions(id);
      setKbVersionsMap((prev) => ({ ...prev, [id]: vRes.versions }));
    }
  };

  const handleToggleVersions = async (articleId: string) => {
    if (openVersionsKbId === articleId) {
      setOpenVersionsKbId(null);
      return;
    }
    setOpenVersionsKbId(articleId);
    if (!onFetchKbVersions) return;
    setLoadingVersionsId(articleId);
    try {
      const res = await onFetchKbVersions(articleId);
      setKbVersionsMap((prev) => ({ ...prev, [articleId]: res.versions }));
    } catch (err) {
      setAdminError(err instanceof Error ? err.message : 'Failed to load version history.');
    } finally {
      setLoadingVersionsId(null);
    }
  };

  const handleRollbackVersion = async (articleId: string, version: number) => {
    if (!onRollbackKbVersion) return;
    const key = `${articleId}:${version}`;
    setRollingBackVersion(key);
    setAdminError(null);
    try {
      const updatedVersions = await onRollbackKbVersion(articleId, version);
      setKbVersionsMap((prev) => ({ ...prev, [articleId]: updatedVersions }));
      setNotice(`Restored ${articleId} to v${version} and re-indexed ChromaDB.`);
      setTimeout(() => setNotice(null), 3500);
      await loadKbGaps();
    } catch (err) {
      setAdminError(err instanceof Error ? err.message : 'Rollback failed.');
    } finally {
      setRollingBackVersion(null);
    }
  };

  const handleCreateArticleFromGap = (gap: KnowledgeGap) => {
    setCreatePolicyMode('kb');
    setKbTitle(gap.question);
    setKbContent('');
    setNotice('Prefilled AI rule title from unanswered question. Author the policy content and click Add AI Knowledge Rule.');
    setTimeout(() => setNotice(null), 5000);
    setTimeout(() => kbTitleInputRef.current?.focus(), 50);
  };

  const handleDismissGap = async (gapId: string) => {
    if (!onDismissKbGap) return;
    try {
      await onDismissKbGap(gapId);
      await loadKbGaps();
    } catch (err) {
      setAdminError(err instanceof Error ? err.message : 'Failed to dismiss gap.');
    }
  };

  const handleStartEditPolicy = (policyDoc: CompanyPolicy) => {
    setEditingPolicyId(policyDoc.id);
    setEditPolicyTitle(policyDoc.title);
    setEditPolicySummary(policyDoc.summary);
    setEditPolicyContent(policyDoc.content);
  };

  const handleSaveEditPolicy = async (id: string) => {
    if (!editPolicyTitle.trim() || !editPolicyContent.trim()) return;
    await onUpdateCompanyPolicy(id, {
      title: editPolicyTitle.trim(),
      summary: editPolicySummary.trim() || editPolicyTitle.trim(),
      content: editPolicyContent.trim(),
    });
    setEditingPolicyId(null);
    setNotice('Company policy updated for autonomous AI agents.');
    setTimeout(() => setNotice(null), 3000);
  };

  const handleJumpToAlertTicket = async (
    notificationId: string,
    ticketId: string
  ) => {
    setSelectedTicketId(ticketId);
    setActiveTab('inbox');
    setAlertsOpen(false);
    await onMarkNotificationRead(notificationId);
  };

  const handleEnableDesktopAlerts = async () => {
    if (typeof window !== 'undefined' && 'Notification' in window) {
      const permission = await window.Notification.requestPermission();
      if (permission === 'granted') {
        setNotice('Desktop alerts enabled for urgent and critical events.');
        setTimeout(() => setNotice(null), 3000);
      }
    }
  };

  return (
    <div className="h-screen flex overflow-hidden bg-[#111214] text-zinc-100">
      {/* Left Icon Rail */}
      <aside className="w-14 shrink-0 border-r border-white/[0.08] bg-[#141518] flex flex-col items-center justify-between py-3.5">
        <div className="flex flex-col items-center gap-4">
          <button
            type="button"
            onClick={() => setActiveTab('inbox')}
            title="DeskPilot AI Support Desk"
            className="w-9 h-9 rounded-lg bg-[#F5B74B] text-[#141518] flex items-center justify-center font-serif italic font-bold text-lg"
          >
            d
          </button>

          <nav className="flex flex-col items-center gap-2 mt-2">
            <button
              type="button"
              onClick={() => setActiveTab('inbox')}
              title="Inbox"
              className={`w-9 h-9 rounded-lg flex items-center justify-center transition-colors ${
                activeTab === 'inbox'
                  ? 'bg-white/[0.1] text-white'
                  : 'text-zinc-500 hover:text-zinc-200 hover:bg-white/[0.04]'
              }`}
            >
              <MessageSquare className="h-4 w-4" />
            </button>

            <button
              type="button"
              onClick={() => setActiveTab('analytics')}
              title="Support Analytics & KPIs"
              className={`w-9 h-9 rounded-lg flex items-center justify-center transition-colors ${
                activeTab === 'analytics'
                  ? 'bg-white/[0.1] text-white'
                  : 'text-zinc-500 hover:text-zinc-200 hover:bg-white/[0.04]'
              }`}
            >
              <BarChart3 className="h-4 w-4" />
            </button>

            <button
              type="button"
              onClick={() => setActiveTab('policies')}
              title="Company Policies & Knowledge Base"
              className={`w-9 h-9 rounded-lg flex items-center justify-center transition-colors ${
                activeTab === 'policies'
                  ? 'bg-white/[0.1] text-white'
                  : 'text-zinc-500 hover:text-zinc-200 hover:bg-white/[0.04]'
              }`}
            >
              <ShieldCheck className="h-4 w-4" />
            </button>

            <button
              type="button"
              onClick={() => setActiveTab('automation')}
              title="Automation & Deployment"
              className={`w-9 h-9 rounded-lg flex items-center justify-center transition-colors ${
                activeTab === 'automation'
                  ? 'bg-white/[0.1] text-white'
                  : 'text-zinc-500 hover:text-zinc-200 hover:bg-white/[0.04]'
              }`}
            >
              <Sliders className="h-4 w-4" />
            </button>

            <button
              type="button"
              onClick={() => setActiveTab('orders')}
              title="Orders & Customers"
              className={`w-9 h-9 rounded-lg flex items-center justify-center transition-colors ${
                activeTab === 'orders'
                  ? 'bg-white/[0.1] text-white'
                  : 'text-zinc-500 hover:text-zinc-200 hover:bg-white/[0.04]'
              }`}
            >
              <Package className="h-4 w-4" />
            </button>
          </nav>
        </div>

        <div className="flex flex-col items-center gap-2">
          <button
            type="button"
            disabled={resettingDemo}
            onClick={async () => {
              if (resettingDemo) return;
              setResettingDemo(true);
              setAdminError(null);
              try {
                await onResetDemo();
                setNotice('Demo database reset to fresh state.');
                setTimeout(() => setNotice(null), 3500);
              } catch (err) {
                setAdminError(
                  err instanceof Error ? err.message : 'Failed to reset demo.'
                );
              } finally {
                setResettingDemo(false);
              }
            }}
            title="Reset Demo Data"
            className="w-9 h-9 rounded-lg flex items-center justify-center text-zinc-500 hover:text-zinc-200 hover:bg-white/[0.04] transition-colors disabled:opacity-50"
          >
            <RotateCcw className={`h-4 w-4 ${resettingDemo ? 'animate-spin' : ''}`} />
          </button>
          <button
            type="button"
            onClick={onSwitchAccount}
            title="Switch Account / Sign Out"
            className="w-9 h-9 rounded-lg flex items-center justify-center text-zinc-500 hover:text-amber-400 hover:bg-white/[0.04] transition-colors"
          >
            <LogOut className="h-4 w-4" />
          </button>
        </div>
      </aside>

      {/* Main Content Area */}
      {activeTab === 'inbox' ? (
        <div className="flex-1 flex min-w-0 min-h-0">
          {/* Conversation List Column */}
          <div className="w-[290px] shrink-0 border-r border-white/[0.08] bg-[#141518] flex flex-col min-h-0">
            <div className="px-4 pt-4 pb-3">
              <div className="font-serif italic text-xl text-[#F5B74B] leading-none">
                DeskPilot
              </div>
              <div className="mt-1 text-[10px] tracking-[0.14em] text-zinc-500 font-medium">
                AI SUPPORT DESK
              </div>

              <div className="mt-3.5 relative">
                <Search className="h-3.5 w-3.5 text-zinc-500 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="search"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Search conversations"
                  className="w-full pl-8 pr-3 py-2 text-xs bg-[#1C1E22] border border-white/[0.08] rounded-lg text-zinc-200 placeholder:text-zinc-500 focus:outline-none focus:border-[#F5B74B]/60"
                />
              </div>

              {state.analyticsSummary && (
                <button
                  type="button"
                  onClick={() => setActiveTab('analytics')}
                  className="mt-2.5 w-full px-2.5 py-1.5 rounded-lg bg-[#1C1E22] border border-white/[0.06] hover:border-white/[0.14] flex items-center justify-between text-[11px] transition-colors"
                >
                  <span className="text-zinc-400">AI resolution today</span>
                  <span className="font-mono font-semibold text-emerald-400 tabular-nums">
                    {state.analyticsSummary.aiResolutionRateToday}%
                  </span>
                </button>
              )}
            </div>

            <div className="flex-1 overflow-y-auto px-3 pb-4 space-y-4">
              <div className="flex items-center justify-between px-1 text-[11px] font-medium text-zinc-500">
                <span>INBOX</span>
                <span className="font-mono tabular-nums">{state.tickets.length}</span>
              </div>

              {/* OPEN Section */}
              <div className="space-y-1.5">
                <div className="flex items-center justify-between px-1 text-[11px] font-medium text-zinc-500">
                  <span>OPEN</span>
                  <div className="flex items-center gap-2">
                    <div className="flex items-center bg-[#1C1E22] border border-white/[0.06] rounded p-0.5 text-[10px]">
                      <button
                        type="button"
                        onClick={() => setSortMode('sentiment')}
                        className={`px-1.5 py-0.5 rounded transition-colors ${
                          sortMode === 'sentiment'
                            ? 'bg-white/[0.1] text-zinc-100'
                            : 'text-zinc-500 hover:text-zinc-300'
                        }`}
                      >
                        Urgency
                      </button>
                      <button
                        type="button"
                        onClick={() => setSortMode('recent')}
                        className={`px-1.5 py-0.5 rounded transition-colors ${
                          sortMode === 'recent'
                            ? 'bg-white/[0.1] text-zinc-100'
                            : 'text-zinc-500 hover:text-zinc-300'
                        }`}
                      >
                        Recent
                      </button>
                    </div>
                    <button
                      type="button"
                      onClick={handleAutoTriageAll}
                      disabled={triagingAll}
                      title="Auto-triage all open tickets with Gemini"
                      className="text-zinc-400 hover:text-[#F5B74B] transition-colors disabled:opacity-50"
                    >
                      {triagingAll ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Plus className="h-3.5 w-3.5" />
                      )}
                    </button>
                  </div>
                </div>

                {openTickets.length === 0 ? (
                  <div className="px-2 py-3 text-xs text-zinc-500">
                    No open conversations match your filter.
                  </div>
                ) : (
                  openTickets.map((t) => {
                  const selected = activeTicket?.id === t.id;
                  const priorityColor =
                    t.priority === 'P1'
                      ? 'text-red-400 bg-red-500/15'
                      : t.priority === 'P2'
                      ? 'text-[#F5B74B] bg-[#F5B74B]/15'
                      : 'text-emerald-400 bg-emerald-500/15';
                  const score = t.sentimentScore;
                  const sentimentClass =
                    score === null
                      ? 'text-zinc-500'
                      : score <= 30
                      ? 'text-red-400'
                      : score <= 55
                      ? 'text-amber-300'
                      : score <= 79
                      ? 'text-zinc-400'
                      : 'text-emerald-400';

                  return (
                    <button
                      key={t.id}
                      type="button"
                      onClick={() => setSelectedTicketId(t.id)}
                      className={`w-full text-left p-3 rounded-lg border transition-colors ${
                        selected
                          ? 'bg-[#1D1F24] border-white/[0.12]'
                          : 'bg-transparent border-transparent hover:bg-white/[0.03]'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-semibold text-zinc-100 truncate">
                          {shortCustomerName(t.customerName)}
                        </span>
                        <div className="flex items-center gap-1.5 shrink-0">
                          {score !== null && (
                            <span
                              className={`font-mono text-[10px] font-medium tabular-nums ${sentimentClass}`}
                              title={t.sentimentReason || 'Gemini Sentiment Score'}
                            >
                              {score}/100 {t.sentimentLabel ?? ''}
                            </span>
                          )}
                          <span
                            className={`font-mono text-[10px] font-semibold px-1.5 py-0.5 rounded ${priorityColor}`}
                          >
                            {t.priority}
                          </span>
                        </div>
                      </div>
                      <div className="mt-1 text-xs text-zinc-300 line-clamp-1">
                        {t.subject}
                      </div>
                      <div className="mt-1.5 flex items-center justify-between gap-1 text-[11px] text-zinc-500">
                        <div className="flex items-center gap-1.5 truncate">
                          <span>{t.topic}</span>
                          {t.humanRequested && (
                            <>
                              <span>·</span>
                              <span className="text-red-400 font-medium">
                                Human Req
                              </span>
                            </>
                          )}
                        </div>
                        <span className="font-mono text-[10px] text-[#F5B74B] tabular-nums shrink-0">
                          {formatSlaCountdown(t.status, t.slaDueAt, t.slaDueLabel)}
                        </span>
                      </div>
                    </button>
                  );
                  })
                )}
              </div>

              {/* RESOLVED Section */}
              <div className="space-y-1.5 pt-2 border-t border-white/[0.06]">
                <div className="flex items-center justify-between px-1 text-[11px] font-medium text-zinc-500">
                  <span>RESOLVED</span>
                  <span className="font-mono tabular-nums">
                    {resolvedTickets.length}
                  </span>
                </div>
                {resolvedTickets.length === 0 ? (
                  <div className="px-2 py-3 text-xs text-zinc-500">
                    No resolved conversations yet.
                  </div>
                ) : (
                  resolvedTickets.map((t) => {
                  const selected = activeTicket?.id === t.id;
                  return (
                    <button
                      key={t.id}
                      type="button"
                      onClick={() => setSelectedTicketId(t.id)}
                      className={`w-full text-left p-3 rounded-lg border transition-colors ${
                        selected
                          ? 'bg-[#1D1F24] border-white/[0.12]'
                          : 'bg-transparent border-transparent hover:bg-white/[0.03]'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-medium text-zinc-300 truncate">
                          {shortCustomerName(t.customerName)}
                        </span>
                        <div className="flex items-center gap-2 shrink-0 text-[11px]">
                          {t.sentimentScore !== null && (
                            <span className="font-mono tabular-nums text-emerald-400">
                              {t.sentimentScore}/100
                            </span>
                          )}
                          <span className="text-zinc-500">Closed</span>
                        </div>
                      </div>
                      <div className="mt-1 text-xs text-zinc-400 line-clamp-1">
                        {t.subject}
                      </div>
                    </button>
                  );
                  })
                )}
              </div>
            </div>
          </div>

          {/* Center Conversation Column */}
          <div className="flex-1 flex flex-col min-w-0 min-h-0 bg-[#111214]">
            {/* Top Workspace Header */}
            <header className="h-14 shrink-0 px-6 border-b border-white/[0.08] flex items-center justify-between gap-4">
              <div className="text-xs font-medium tracking-wider text-zinc-500 whitespace-nowrap">
                WORKSPACE <span className="mx-1.5 text-zinc-700">/</span>{' '}
                <span className="text-zinc-200">INBOX</span>
              </div>

              <div className="flex items-center gap-3 shrink-0 relative">
                <button
                  type="button"
                  onClick={handleToggleAutoDeploy}
                  className={`px-3 py-1.5 text-xs font-medium rounded-lg border transition-colors whitespace-nowrap ${
                    state.policy.autoDeployEnabled
                      ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300 hover:bg-emerald-500/15'
                      : 'border-amber-500/30 bg-amber-500/10 text-amber-300 hover:bg-amber-500/15'
                  }`}
                >
                  {state.policy.autoDeployEnabled
                    ? 'Autonomous Mode: Fast & Live'
                    : 'Mode: Review Before Send'}
                </button>

                {/* Urgent & Critical Notifications Bell */}
                <div className="relative">
                  <button
                    type="button"
                    onClick={() => setAlertsOpen((v) => !v)}
                    title="Urgent & Critical Alerts"
                    className={`relative inline-flex items-center gap-1.5 px-2.5 py-1.5 text-xs font-medium rounded-lg border transition-colors whitespace-nowrap ${
                      unreadNotifications.length > 0
                        ? 'border-red-500/40 bg-red-500/15 text-red-200 hover:bg-red-500/20'
                        : 'border-white/[0.1] text-zinc-300 hover:text-white'
                    }`}
                  >
                    <Bell className="h-3.5 w-3.5" />
                    <span className="font-mono tabular-nums">
                      {unreadNotifications.length}
                    </span>
                  </button>

                  {alertsOpen && (
                    <div className="absolute right-0 mt-2 w-96 bg-[#191B1F] border border-white/[0.12] rounded-xl shadow-2xl z-40 overflow-hidden">
                      <div className="px-4 py-3 border-b border-white/[0.08] flex items-center justify-between gap-2">
                        <div className="text-xs font-semibold text-white">
                          Urgent &amp; Critical Alerts ({unreadNotifications.length} unread)
                        </div>
                        <div className="flex items-center gap-3 text-[11px]">
                          {typeof window !== 'undefined' &&
                            'Notification' in window &&
                            window.Notification.permission !== 'granted' && (
                              <button
                                type="button"
                                onClick={handleEnableDesktopAlerts}
                                className="text-[#F5B74B] hover:underline"
                              >
                                Desktop alerts
                              </button>
                            )}
                          {unreadNotifications.length > 0 && (
                            <button
                              type="button"
                              onClick={() => void onMarkAllNotificationsRead()}
                              className="text-zinc-400 hover:text-white"
                            >
                              Mark all read
                            </button>
                          )}
                        </div>
                      </div>

                      <div className="max-h-80 overflow-y-auto divide-y divide-white/[0.06]">
                        {state.notifications.length === 0 ? (
                          <div className="p-5 text-xs text-zinc-500 text-center">
                            No urgent or critical notifications right now.
                          </div>
                        ) : (
                          state.notifications.map((n) => (
                            <div
                              key={n.id}
                              className={`p-3.5 space-y-1.5 ${
                                n.read ? 'opacity-60' : 'bg-red-500/[0.04]'
                              }`}
                            >
                              <div className="flex items-center justify-between gap-2 text-[11px]">
                                <span
                                  className={`font-mono font-semibold uppercase ${
                                    n.severity === 'critical'
                                      ? 'text-red-400'
                                      : 'text-amber-300'
                                  }`}
                                >
                                  {n.severity} · {n.ticketId}
                                </span>
                                <span className="font-mono text-zinc-500 tabular-nums">
                                  {formatTimeOnly(n.createdAt)}
                                </span>
                              </div>
                              <div className="text-xs font-semibold text-zinc-100">
                                {n.customerName} — {n.title}
                              </div>
                              <p className="text-[11px] text-zinc-400 leading-relaxed">
                                {n.reason}
                              </p>
                              <div className="pt-1 flex items-center justify-between">
                                <button
                                  type="button"
                                  onClick={() =>
                                    void handleJumpToAlertTicket(n.id, n.ticketId)
                                  }
                                  className="text-[11px] font-medium text-[#F5B74B] hover:underline"
                                >
                                  Open ticket →
                                </button>
                                {!n.read && (
                                  <button
                                    type="button"
                                    onClick={() => void onMarkNotificationRead(n.id)}
                                    className="text-[11px] text-zinc-500 hover:text-zinc-200"
                                  >
                                    Dismiss
                                  </button>
                                )}
                              </div>
                            </div>
                          ))
                        )}
                      </div>
                    </div>
                  )}
                </div>

                <button
                  type="button"
                  onClick={() => setActiveTab('policies')}
                  className="px-3 py-1.5 text-xs font-medium text-zinc-300 hover:text-white border border-white/[0.1] rounded-lg transition-colors whitespace-nowrap"
                >
                  Policies ({state.companyPolicies.filter((p) => p.enabledForAutomation).length})
                </button>

                <button
                  type="button"
                  onClick={onViewWebsite}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium text-zinc-300 hover:text-white border border-white/[0.1] rounded-lg transition-colors whitespace-nowrap"
                >
                  <span>Storefront</span>
                  <ExternalLink className="h-3 w-3" />
                </button>

                <button
                  type="button"
                  onClick={onSwitchAccount}
                  title={`Signed in as ${user.name} — Click to switch account`}
                  className="w-8 h-8 rounded-full bg-[#D99B72] text-[#141518] text-xs font-semibold flex items-center justify-center shrink-0"
                >
                  {getInitials(user.name)}
                </button>
              </div>
            </header>

            {unreadNotifications.length > 0 && (
              <div className="px-6 py-2 bg-red-500/10 border-b border-red-500/25 flex flex-wrap items-center justify-between gap-3 text-xs text-red-200">
                <div className="flex items-center gap-2 min-w-0">
                  <AlertTriangle className="h-3.5 w-3.5 text-red-400 shrink-0" />
                  <span className="truncate">
                    <span className="font-semibold text-red-300 uppercase">
                      {unreadNotifications[0].severity}:
                    </span>{' '}
                    {unreadNotifications[0].customerName} ({unreadNotifications[0].ticketId}) —{' '}
                    {unreadNotifications[0].title}
                  </span>
                </div>
                <div className="flex items-center gap-3 shrink-0">
                  <button
                    type="button"
                    onClick={() =>
                      void handleJumpToAlertTicket(
                        unreadNotifications[0].id,
                        unreadNotifications[0].ticketId
                      )
                    }
                    className="font-semibold text-[#F5B74B] hover:underline whitespace-nowrap"
                  >
                    Inspect Case →
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      void onMarkNotificationRead(unreadNotifications[0].id)
                    }
                    className="text-zinc-400 hover:text-white whitespace-nowrap"
                  >
                    Dismiss
                  </button>
                </div>
              </div>
            )}

            {notice && (
              <div className="px-6 py-2 bg-emerald-500/10 border-b border-emerald-500/20 text-xs text-emerald-300">
                {notice}
              </div>
            )}
            {adminError && (
              <div className="px-6 py-2 bg-red-500/10 border-b border-red-500/20 text-xs text-red-300 flex items-center justify-between">
                <span>{adminError}</span>
                <button
                  type="button"
                  onClick={() => setAdminError(null)}
                  className="underline"
                >
                  Dismiss
                </button>
              </div>
            )}

            {!activeTicket ? (
              <div className="flex-1 flex items-center justify-center text-sm text-zinc-500">
                Select a conversation from the inbox.
              </div>
            ) : (
              <>
                {/* Conversation Subject Header */}
                <div className="px-6 py-4 border-b border-white/[0.08] flex items-center justify-between gap-4">
                  <div className="flex items-center gap-3 min-w-0">
                    <div className="w-9 h-9 rounded-full bg-[#D99B72] text-[#141518] text-xs font-semibold flex items-center justify-center shrink-0">
                      {getInitials(activeTicket.customerName)}
                    </div>
                    <div className="min-w-0">
                      <div className="text-sm font-semibold text-zinc-100 truncate">
                        {activeTicket.customerName}
                      </div>
                      <div className="text-xs text-zinc-400 truncate">
                        Customer · Online store
                        {activeTicket.orderId ? ` · ${activeTicket.orderId}` : ''}
                      </div>
                    </div>
                  </div>

                  <div className="flex items-center gap-2 shrink-0">
                    {activeTicket.status !== 'Resolved' && (
                      <button
                        type="button"
                        onClick={() =>
                          onUpdateTicket(activeTicket.id, {
                            aiPausedForHuman: !activeTicket.aiPausedForHuman,
                          })
                        }
                        className={`inline-flex items-center gap-1.5 px-3.5 py-1.5 text-xs font-medium border rounded-lg transition-colors whitespace-nowrap ${
                          activeTicket.aiPausedForHuman
                            ? 'text-amber-300 bg-amber-500/10 hover:bg-amber-500/20 border-amber-500/30'
                            : 'text-zinc-200 bg-[#1D1F24] hover:bg-[#252830] border-white/[0.1]'
                        }`}
                      >
                        <span>
                          {activeTicket.aiPausedForHuman
                            ? 'Hand back to AI'
                            : 'Take over'}
                        </span>
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() =>
                        onUpdateTicket(activeTicket.id, {
                          status:
                            activeTicket.status === 'Resolved'
                              ? 'Open'
                              : 'Resolved',
                        })
                      }
                      className="inline-flex items-center gap-1.5 px-3.5 py-1.5 text-xs font-medium text-zinc-200 bg-[#1D1F24] hover:bg-[#252830] border border-white/[0.1] rounded-lg transition-colors whitespace-nowrap"
                    >
                      <Check className="h-3.5 w-3.5 text-emerald-400" />
                      <span>
                        {activeTicket.status === 'Resolved'
                          ? 'Reopen'
                          : 'Resolve'}
                      </span>
                    </button>
                  </div>
                </div>

                {/* Human Assistance Banner */}
                {activeTicket.humanRequested && (
                  <div className="px-6 py-2.5 bg-red-500/10 border-b border-red-500/20 flex flex-wrap items-center justify-between gap-3 text-xs text-red-200">
                    <span>
                      Customer requested human assistance:{' '}
                      <span className="text-red-100 font-medium">
                        {activeTicket.humanRequestedReason}
                      </span>
                    </span>
                    <button
                      type="button"
                      onClick={() =>
                        onUpdateTicket(activeTicket.id, {
                          aiPausedForHuman: false,
                          status: 'Open',
                        })
                      }
                      className="text-xs font-medium text-amber-300 hover:underline whitespace-nowrap"
                    >
                      Resume AI Auto-Reply
                    </button>
                  </div>
                )}

                {/* Chat Messages */}
                <div className="flex-1 overflow-y-auto px-6 py-5 space-y-5">
                  {activeTicket.messages.map((msg) => {
                    const isCustomer = msg.role === 'customer';
                    return (
                      <div
                        key={msg.id}
                        className={`flex flex-col ${
                          isCustomer ? 'items-end' : 'items-start'
                        }`}
                      >
                        <div className="text-[11px] text-zinc-500 mb-1.5">
                          {msg.authorName} · {formatTimeOnly(msg.createdAt)}
                        </div>

                        <div
                          className={`flex items-end gap-2.5 max-w-[82%] ${
                            isCustomer ? 'flex-row-reverse' : 'flex-row'
                          }`}
                        >
                          {!isCustomer && (
                            <div
                              className={`w-7 h-7 rounded-md flex items-center justify-center text-xs shrink-0 ${
                                msg.role === 'admin'
                                  ? 'bg-[#D99B72] text-[#141518] font-semibold'
                                  : 'bg-[#1E2025] border border-white/[0.08] font-serif italic text-[#F5B74B]'
                              }`}
                            >
                              {msg.role === 'admin' ? getInitials(msg.authorName) : 'd'}
                            </div>
                          )}

                          <div
                            className={`rounded-xl px-4 py-3 text-sm leading-relaxed ${
                              isCustomer
                                ? 'bg-[#F2EDE4] text-[#18181B]'
                                : 'bg-[#1E2025] border border-white/[0.07] text-zinc-100'
                            }`}
                          >
                            <div>{msg.body}</div>

                            {msg.toolChips && msg.toolChips.length > 0 && (
                              <div className="mt-2.5 flex flex-wrap gap-1.5">
                                {msg.toolChips.map((chip, idx) => (
                                  <span
                                    key={idx}
                                    className="inline-flex items-center gap-1 px-2 py-0.5 text-[11px] font-mono text-[#F5B74B] bg-[#F5B74B]/10 border border-[#F5B74B]/30 rounded"
                                  >
                                    {chip.label}
                                  </span>
                                ))}
                              </div>
                            )}

                            <div
                              className={`mt-1.5 text-[10px] font-mono tabular-nums ${
                                isCustomer ? 'text-zinc-500' : 'text-zinc-500'
                              }`}
                            >
                              {formatTimeOnly(msg.createdAt)}
                            </div>
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>

                {/* Human Admin Reply Bar */}
                <form
                  onSubmit={handleSendHumanReply}
                  className="px-6 py-4 border-t border-white/[0.08] bg-[#141518] flex items-center gap-3"
                >
                  <input
                    type="text"
                    maxLength={4000}
                    value={adminReply}
                    onChange={(e) => setAdminReply(e.target.value)}
                    placeholder={`Reply to ${activeTicket.customerName} as ${user.name}...`}
                    className="flex-1 px-3.5 py-2.5 text-sm bg-[#1C1E22] border border-white/[0.08] rounded-lg text-zinc-100 placeholder:text-zinc-500 focus:outline-none focus:border-[#F5B74B]/60"
                  />
                  <button
                    type="button"
                    disabled={runningAiId === activeTicket.id}
                    onClick={() => handleRunAi(activeTicket.id, 'draft')}
                    className="inline-flex items-center gap-1.5 px-3.5 py-2.5 text-xs font-medium text-zinc-200 bg-[#1D1F24] hover:bg-[#252830] border border-white/[0.1] rounded-lg whitespace-nowrap disabled:opacity-50"
                  >
                    {runningAiId === activeTicket.id ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Sparkles className="h-3.5 w-3.5 text-[#F5B74B]" />
                    )}
                    <span>Draft AI</span>
                  </button>
                  <button
                    type="submit"
                    disabled={sendingReply || !adminReply.trim()}
                    className="inline-flex items-center gap-1.5 px-4 py-2.5 text-xs font-semibold text-[#141518] bg-[#F5B74B] hover:bg-amber-300 rounded-lg whitespace-nowrap disabled:opacity-50"
                  >
                    <Send className="h-3.5 w-3.5" />
                    <span>Send Human Reply</span>
                  </button>
                </form>
              </>
            )}
          </div>

          {/* Right Ticket Details Inspector */}
          {activeTicket && (
            <aside className="hidden xl:flex w-[328px] shrink-0 border-l border-white/[0.08] bg-[#141518] flex-col overflow-y-auto p-4 space-y-3.5">
              <div className="flex items-center justify-between px-1">
                <h2 className="text-sm font-semibold text-zinc-100">
                  Ticket details
                </h2>
              </div>

              {/* CUSTOMER CARD */}
              <div className="bg-[#191B1F] border border-white/[0.08] rounded-xl p-4 space-y-3.5">
                <div className="flex items-center justify-between text-[11px] font-medium text-zinc-500">
                  <span>CUSTOMER</span>
                  <button
                    type="button"
                    onClick={() => setShowProfileDrawer((v) => !v)}
                    className="text-zinc-300 hover:text-white"
                  >
                    {showProfileDrawer ? 'HIDE PROFILE' : 'VIEW PROFILE ↗'}
                  </button>
                </div>

                <div className="flex items-center gap-3">
                  <div className="w-9 h-9 rounded-full bg-[#D99B72] text-[#141518] text-xs font-semibold flex items-center justify-center shrink-0">
                    {getInitials(activeTicket.customerName)}
                  </div>
                  <div className="min-w-0">
                    <div className="text-sm font-semibold text-zinc-100 truncate">
                      {activeTicket.customerName}
                    </div>
                    <div className="text-xs text-zinc-400 truncate">
                      {activeTicket.customerEmail}
                    </div>
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-3 pt-1 text-xs">
                  <div>
                    <div className="text-[10px] text-zinc-500">ORDERS</div>
                    <div className="mt-0.5 font-medium text-zinc-100 tabular-nums">
                      {activeCustomer?.ordersCount ?? 1} orders
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] text-zinc-500">LIFETIME VALUE</div>
                    <div className="mt-0.5 font-mono font-medium text-zinc-100 tabular-nums">
                      {formatInr(activeCustomer?.lifetimeValueInr ?? 0)}
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] text-zinc-500">SEGMENT</div>
                    <div className="mt-0.5 font-medium text-zinc-100">
                      {activeCustomer?.segment ?? 'Returning'}
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] text-zinc-500">LAST ORDER</div>
                    <div className="mt-0.5 font-medium text-zinc-100">
                      {activeCustomer?.lastOrderLabel ?? 'Recent'}
                    </div>
                  </div>
                </div>

                {showProfileDrawer && activeCustomer && (
                  <div className="pt-3 border-t border-white/[0.08] text-xs text-zinc-400 space-y-1">
                    <div className="text-zinc-500 text-[10px]">SHIPPING ADDRESS</div>
                    <div className="text-zinc-300">{activeCustomer.address}</div>
                  </div>
                )}
              </div>

              {/* TICKET CARD */}
              <div className="bg-[#191B1F] border border-white/[0.08] rounded-xl p-4 space-y-3">
                <div className="flex items-center justify-between text-[11px] font-medium text-zinc-500">
                  <span>TICKET</span>
                  <button
                    type="button"
                    onClick={() => setEditingTicketMeta((v) => !v)}
                    className="text-zinc-300 hover:text-white"
                  >
                    {editingTicketMeta ? 'DONE' : 'EDIT'}
                  </button>
                </div>

                {editingTicketMeta ? (
                  <div className="space-y-2.5 text-xs">
                    <div>
                      <label className="text-[10px] text-zinc-500 block mb-1">
                        STATUS
                      </label>
                      <select
                        value={activeTicket.status}
                        onChange={(e) =>
                          onUpdateTicket(activeTicket.id, {
                            status: e.target.value as TicketStatus,
                          })
                        }
                        className="w-full px-2.5 py-1.5 bg-[#111214] border border-white/[0.1] rounded text-zinc-100"
                      >
                        <option value="Open">Open</option>
                        <option value="AI Handled">AI Handled</option>
                        <option value="Human Requested">Human Requested</option>
                        <option value="Pending Approval">Pending Approval</option>
                        <option value="Resolved">Resolved</option>
                      </select>
                    </div>
                    <div>
                      <label className="text-[10px] text-zinc-500 block mb-1">
                        PRIORITY
                      </label>
                      <select
                        value={activeTicket.priority}
                        onChange={(e) =>
                          onUpdateTicket(activeTicket.id, {
                            priority: e.target.value as TicketPriority,
                          })
                        }
                        className="w-full px-2.5 py-1.5 bg-[#111214] border border-white/[0.1] rounded text-zinc-100"
                      >
                        <option value="P1">P1 · Urgent</option>
                        <option value="P2">P2 · High</option>
                        <option value="P3">P3 · Normal</option>
                      </select>
                    </div>
                  </div>
                ) : (
                  <div className="grid grid-cols-2 gap-3 text-xs">
                    <div>
                      <div className="text-[10px] text-zinc-500">ID</div>
                      <div className="mt-0.5 font-mono text-zinc-100">
                        {activeTicket.id}
                      </div>
                    </div>
                    <div>
                      <div className="text-[10px] text-zinc-500">STATUS</div>
                      <div
                        className={`mt-0.5 font-medium ${
                          activeTicket.status === 'Human Requested'
                            ? 'text-red-400'
                            : activeTicket.status === 'Resolved'
                            ? 'text-emerald-400'
                            : 'text-[#F5B74B]'
                        }`}
                      >
                        {activeTicket.status}
                      </div>
                    </div>
                    <div>
                      <div className="text-[10px] text-zinc-500">PRIORITY</div>
                      <div
                        className={`mt-0.5 font-medium ${
                          activeTicket.priority === 'P1'
                            ? 'text-red-400'
                            : activeTicket.priority === 'P2'
                            ? 'text-amber-300'
                            : 'text-rose-300'
                        }`}
                      >
                        {activeTicket.priorityLabel}
                      </div>
                    </div>
                    <div>
                      <div className="text-[10px] text-zinc-500">SLA DUE</div>
                      <div className="mt-0.5 font-medium text-[#F5B74B] tabular-nums">
                        {formatSlaCountdown(activeTicket.status, activeTicket.slaDueAt, activeTicket.slaDueLabel)}
                      </div>
                    </div>
                    <div>
                      <div className="text-[10px] text-zinc-500">ASSIGNED TO</div>
                      <div className="mt-0.5 font-medium text-zinc-100">
                        {activeTicket.assignedTo}
                      </div>
                    </div>
                    <div>
                      <div className="text-[10px] text-zinc-500">TOPIC</div>
                      <div className="mt-0.5 font-medium text-zinc-100">
                        {activeTicket.topic}
                      </div>
                    </div>
                  </div>
                )}

                <div className="pt-3 border-t border-white/[0.08] space-y-1.5">
                  <div className="flex items-center justify-between text-[10px]">
                    <span className="text-zinc-500 font-medium">
                      SENTIMENT (GEMINI)
                    </span>
                    <button
                      type="button"
                      disabled={scoringSentimentId === activeTicket.id}
                      onClick={() => handleAnalyzeSentiment(activeTicket.id)}
                      className="text-[#F5B74B] hover:underline disabled:opacity-50"
                    >
                      {scoringSentimentId === activeTicket.id
                        ? 'Scoring...'
                        : 'Re-score'}
                    </button>
                  </div>

                  {activeTicket.sentimentScore !== null ? (
                    <>
                      <div className="flex items-baseline justify-between">
                        <span
                          className={`text-xs font-semibold ${
                            activeTicket.sentimentScore <= 30
                              ? 'text-red-400'
                              : activeTicket.sentimentScore <= 55
                              ? 'text-amber-300'
                              : activeTicket.sentimentScore <= 79
                              ? 'text-zinc-200'
                              : 'text-emerald-400'
                          }`}
                        >
                          {activeTicket.sentimentLabel}
                        </span>
                        <span className="font-mono text-xs font-semibold tabular-nums text-zinc-100">
                          {activeTicket.sentimentScore}/100
                        </span>
                      </div>
                      {activeTicket.sentimentReason && (
                        <p className="text-[11px] text-zinc-400 leading-relaxed">
                          {activeTicket.sentimentReason}
                        </p>
                      )}
                    </>
                  ) : (
                    <div className="text-[11px] text-zinc-500">
                      Not scored yet. Click Re-score to analyze with Gemini.
                    </div>
                  )}
                </div>
              </div>

              {/* Pending Approval Box (when refund > cap) */}
              {activeTicket.pendingApproval && (
                <div className="bg-amber-500/10 border border-amber-500/30 rounded-xl p-4 space-y-3">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[11px] font-semibold text-[#F5B74B]">
                      REFUND APPROVAL REQUIRED
                    </span>
                    {state.dryRun && (
                      <span className="px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wider rounded bg-amber-400/20 text-amber-300 border border-amber-400/40">
                        DEMO MODE
                      </span>
                    )}
                  </div>
                  <div className="text-xs text-zinc-200 leading-relaxed">
                    Gemini queued a{' '}
                    <span className="font-mono font-semibold">
                      {formatInr(activeTicket.pendingApproval.amountInr ?? 0)}
                    </span>{' '}
                    refund for {activeTicket.pendingApproval.orderId}:{' '}
                    {activeTicket.pendingApproval.reason}
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <button
                      type="button"
                      onClick={() =>
                        onApprovalDecision(activeTicket.id, 'approve')
                      }
                      className="py-2 text-xs font-semibold text-[#141518] bg-[#F5B74B] hover:bg-amber-300 rounded-lg"
                    >
                      Approve refund
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        onApprovalDecision(activeTicket.id, 'decline')
                      }
                      className="py-2 text-xs font-medium text-zinc-200 bg-[#1E2025] border border-white/[0.1] hover:bg-white/[0.05] rounded-lg"
                    >
                      Decline
                    </button>
                  </div>
                </div>
              )}

              {/* AI SUGGESTED REPLY CARD */}
              <div className="bg-[#191B1F] border border-white/[0.08] rounded-xl p-4 space-y-3">
                <div className="flex items-center justify-between text-[11px] font-medium">
                  <span className="text-zinc-400">✦ AI SUGGESTED REPLY</span>
                  <div className="flex items-center gap-2">
                    {state.dryRun && (
                      <span className="px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wider rounded bg-amber-400/20 text-amber-300 border border-amber-400/40">
                        DEMO MODE
                      </span>
                    )}
                    <span className="text-emerald-400">
                      {activeTicket.aiSuggestedReply ? 'READY' : 'STANDBY'}
                    </span>
                  </div>
                </div>

                {activeTicket.aiSuggestedReply ? (
                  <>
                    {editingSuggested ? (
                      <textarea
                        rows={5}
                        value={suggestedDraft}
                        onChange={(e) => setSuggestedDraft(e.target.value)}
                        className="w-full p-2.5 text-xs bg-[#111214] border border-white/[0.12] rounded-lg text-zinc-100 leading-relaxed focus:outline-none focus:border-[#F5B74B]"
                      />
                    ) : (
                      <p className="text-xs text-zinc-200 leading-relaxed">
                        {suggestedDraft || activeTicket.aiSuggestedReply}
                      </p>
                    )}

                    <div className="flex items-center justify-between text-[11px] text-zinc-500">
                      <span>
                        Grounded in {activeTicket.aiGroundedSources || 1} source
                      </span>
                      <span className="tabular-nums">
                        {activeTicket.aiSuggestedConfidence ?? 98}% confidence
                      </span>
                    </div>

                    {activeTicket.aiSuggestedCitations &&
                      activeTicket.aiSuggestedCitations.some((c) => c.score > 0) && (
                        <details className="rounded-lg bg-[#111214] border border-white/[0.06] px-2.5 py-1.5 text-[11px] text-zinc-400">
                          <summary className="cursor-pointer select-none font-medium text-zinc-300">
                            Source ({activeTicket.aiSuggestedCitations.filter((c) => c.score > 0).length})
                          </summary>
                          <div className="mt-1.5 space-y-1">
                            {activeTicket.aiSuggestedCitations
                              .filter((c) => c.score > 0)
                              .map((cit, i) => (
                                <div key={i} className="flex items-center justify-between gap-2 font-mono text-[10px]">
                                  <span className="truncate text-zinc-300">
                                    {cit.fileName}
                                    {cit.pageNumber ? ` · p. ${cit.pageNumber}` : ''}
                                  </span>
                                  <span className="shrink-0 text-amber-300 tabular-nums">
                                    {cit.score.toFixed(2)}
                                  </span>
                                </div>
                              ))}
                          </div>
                        </details>
                      )}

                    <div className="grid grid-cols-2 gap-2 pt-1">
                      <button
                        type="button"
                        disabled={sendingReply}
                        onClick={handleApproveAndSend}
                        className="py-2 px-3 text-xs font-semibold text-[#141518] bg-[#F5B74B] hover:bg-amber-300 rounded-lg transition-colors whitespace-nowrap disabled:opacity-50"
                      >
                        Approve &amp; send
                      </button>
                      <button
                        type="button"
                        onClick={() => setEditingSuggested((v) => !v)}
                        className="py-2 px-3 text-xs font-medium text-zinc-200 bg-[#1E2025] hover:bg-[#272A30] border border-white/[0.1] rounded-lg transition-colors whitespace-nowrap"
                      >
                        {editingSuggested ? 'Preview' : 'Edit'}
                      </button>
                    </div>
                  </>
                ) : (
                  <div className="space-y-3">
                    <p className="text-xs text-zinc-400 leading-relaxed">
                      {state.policy.autoDeployEnabled
                        ? 'Auto-Response is deployed. Click below to run Gemini immediately on this thread.'
                        : 'Generate a grounded Gemini draft for review before sending.'}
                    </p>
                    <div className="grid grid-cols-2 gap-2">
                      <button
                        type="button"
                        disabled={runningAiId === activeTicket.id}
                        onClick={() => handleRunAi(activeTicket.id, 'send')}
                        className="py-2 px-3 text-xs font-semibold text-[#141518] bg-[#F5B74B] hover:bg-amber-300 rounded-lg transition-colors whitespace-nowrap disabled:opacity-50"
                      >
                        {runningAiId === activeTicket.id
                          ? 'Running...'
                          : 'Auto-respond'}
                      </button>
                      <button
                        type="button"
                        disabled={runningAiId === activeTicket.id}
                        onClick={() => handleRunAi(activeTicket.id, 'draft')}
                        className="py-2 px-3 text-xs font-medium text-zinc-200 bg-[#1E2025] hover:bg-[#272A30] border border-white/[0.1] rounded-lg transition-colors whitespace-nowrap disabled:opacity-50"
                      >
                        Draft reply
                      </button>
                    </div>
                  </div>
                )}
              </div>

              {/* Collapsible Gemini Tool Trace */}
              <div className="bg-[#191B1F] border border-white/[0.08] rounded-xl p-4">
                <button
                  type="button"
                  onClick={() => setTraceExpanded((v) => !v)}
                  className="w-full flex items-center justify-between text-xs font-medium text-zinc-300"
                >
                  <span>
                    Gemini Tool Trace ({activeTicket.agentTrace.length})
                  </span>
                  {traceExpanded ? (
                    <ChevronDown className="h-3.5 w-3.5 text-zinc-500" />
                  ) : (
                    <ChevronRight className="h-3.5 w-3.5 text-zinc-500" />
                  )}
                </button>
                {traceExpanded && (
                  <div className="mt-3 space-y-2">
                    {activeTicket.agentTrace.length === 0 ? (
                      <div className="text-[11px] text-zinc-500">
                        No tool calls recorded yet.
                      </div>
                    ) : (
                      activeTicket.agentTrace.map((step) => (
                        <div
                          key={step.id}
                          className="p-2.5 bg-[#111214] border border-white/[0.06] rounded-lg space-y-1 text-[11px]"
                        >
                          <div className="flex items-center justify-between font-mono">
                            <span className="text-[#F5B74B]">{step.toolName}</span>
                            <span className="text-zinc-500 tabular-nums">
                              {step.durationMs}ms
                            </span>
                          </div>
                          <pre className="font-mono text-[10px] text-zinc-400 whitespace-pre-wrap break-all">
                            {JSON.stringify(step.result)}
                          </pre>
                        </div>
                      ))
                    )}
                  </div>
                )}
              </div>
            </aside>
          )}
        </div>
      ) : activeTab === 'analytics' ? (
        <div className="flex-1 overflow-y-auto p-8 max-w-6xl space-y-6">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <h1 className="font-display text-xl font-semibold text-white">
                Support Analytics &amp; KPIs
              </h1>
              <p className="mt-1 text-sm text-zinc-400">
                Unified metrics computed live from support conversations, SLA timers, CSAT ratings, refunds, and knowledge gaps.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <div className="flex items-center bg-[#191B1F] border border-white/[0.08] rounded-lg p-1 text-xs">
                {(
                  [
                    { key: 'today', label: 'Today' },
                    { key: '7d', label: 'Last 7 Days' },
                    { key: '30d', label: 'Last 30 Days' },
                  ] as const
                ).map((item) => (
                  <button
                    key={item.key}
                    type="button"
                    onClick={() => setAnalyticsRange(item.key)}
                    className={`px-3 py-1.5 rounded-md font-medium transition-colors ${
                      analyticsRange === item.key
                        ? 'bg-[#F5B74B] text-[#141518]'
                        : 'text-zinc-400 hover:text-zinc-200'
                    }`}
                  >
                    {item.label}
                  </button>
                ))}
              </div>
              <button
                type="button"
                onClick={() => void loadAnalytics(analyticsRange)}
                disabled={loadingAnalytics}
                className="px-3 py-2 text-xs font-medium text-zinc-200 border border-white/[0.1] rounded-lg hover:bg-white/[0.05] inline-flex items-center gap-1.5"
              >
                <RotateCcw className={`h-3.5 w-3.5 ${loadingAnalytics ? 'animate-spin' : ''}`} />
                <span>Refresh</span>
              </button>
            </div>
          </div>

          {loadingAnalytics && !analyticsData ? (
            <div className="bg-[#191B1F] border border-white/[0.08] rounded-xl p-10 text-center text-xs text-zinc-400 flex items-center justify-center gap-2">
              <Loader2 className="h-4 w-4 animate-spin text-[#F5B74B]" />
              <span>Computing analytics...</span>
            </div>
          ) : !analyticsData || analyticsData.totalTickets === 0 ? (
            <div className="bg-[#191B1F] border border-white/[0.08] rounded-xl p-10 text-center space-y-2">
              <div className="text-sm font-semibold text-white">No ticket activity in this range</div>
              <p className="text-xs text-zinc-400">
                Switch to Last 7 Days or Last 30 Days, or start a storefront conversation to see live KPIs.
              </p>
            </div>
          ) : (
            <div className="space-y-6">
              {/* KPI Summary Row */}
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
                <div className="bg-[#191B1F] border border-white/[0.08] rounded-xl p-4 space-y-1">
                  <div className="text-[11px] uppercase tracking-wider text-zinc-400">
                    Total Tickets · Resolved
                  </div>
                  <div className="text-2xl font-mono font-semibold text-white tabular-nums">
                    {analyticsData.totalTickets}{' '}
                    <span className="text-sm text-emerald-400 font-normal">
                      · {analyticsData.resolvedCount} resolved
                    </span>
                  </div>
                  <div className="text-xs text-zinc-500">
                    Escalation rate: {analyticsData.escalationRate}%
                  </div>
                </div>

                <div className="bg-[#191B1F] border border-white/[0.08] rounded-xl p-4 space-y-1">
                  <div className="text-[11px] uppercase tracking-wider text-zinc-400">
                    Autonomous AI Resolution Rate
                  </div>
                  <div className="text-2xl font-mono font-semibold text-emerald-400 tabular-nums">
                    {analyticsData.aiResolutionRate}%
                  </div>
                  <div className="text-xs text-zinc-500">
                    {analyticsData.aiResolvedWithoutHumanCount} solved by AI without human intervention
                  </div>
                </div>

                <div className="bg-[#191B1F] border border-white/[0.08] rounded-xl p-4 space-y-1">
                  <div className="text-[11px] uppercase tracking-wider text-zinc-400">
                    First Response &amp; Resolution Speed
                  </div>
                  <div className="text-lg font-mono font-semibold text-[#F5B74B] tabular-nums">
                    AI {analyticsData.avgFirstResponseAiSeconds != null ? `${analyticsData.avgFirstResponseAiSeconds}s` : '—'}
                    {' · '}
                    Human {analyticsData.avgFirstResponseHumanMinutes != null ? `${analyticsData.avgFirstResponseHumanMinutes}m` : '—'}
                  </div>
                  <div className="text-xs text-zinc-500">
                    Avg resolution time:{' '}
                    {analyticsData.avgResolutionTimeHours != null
                      ? `${analyticsData.avgResolutionTimeHours}h`
                      : '—'}
                  </div>
                </div>

                <div className="bg-[#191B1F] border border-white/[0.08] rounded-xl p-4 space-y-1">
                  <div className="text-[11px] uppercase tracking-wider text-zinc-400">
                    SLA Compliance
                  </div>
                  <div className="text-2xl font-mono font-semibold text-white tabular-nums">
                    {analyticsData.slaMetPct}%{' '}
                    <span className="text-sm text-zinc-400 font-normal">met</span>
                  </div>
                  <div className="text-xs text-zinc-500">
                    {analyticsData.slaMetCount} met ·{' '}
                    <span className={analyticsData.slaBreachedCount > 0 ? 'text-red-400' : 'text-zinc-500'}>
                      {analyticsData.slaBreachedCount} breached
                    </span>
                  </div>
                </div>

                <div className="bg-[#191B1F] border border-white/[0.08] rounded-xl p-4 space-y-1">
                  <div className="text-[11px] uppercase tracking-wider text-zinc-400">
                    Customer Satisfaction (CSAT)
                  </div>
                  <div className="text-2xl font-mono font-semibold text-[#F5B74B] tabular-nums flex items-center gap-1.5">
                    <Star className="h-5 w-5 fill-[#F5B74B] text-[#F5B74B]" />
                    <span>
                      {analyticsData.csatAverage != null ? `${analyticsData.csatAverage}/5` : '—'}
                    </span>
                  </div>
                  <div className="text-xs text-zinc-500">
                    {analyticsData.csatCount} customer rating{analyticsData.csatCount === 1 ? '' : 's'}
                  </div>
                </div>

                <div className="bg-[#191B1F] border border-white/[0.08] rounded-xl p-4 space-y-1">
                  <div className="text-[11px] uppercase tracking-wider text-zinc-400">
                    Refunds &amp; Open Knowledge Gaps
                  </div>
                  <div className="text-base font-mono font-semibold text-white tabular-nums">
                    {analyticsData.refundsExecuted.count} executed ({formatInr(analyticsData.refundsExecuted.totalInr)})
                  </div>
                  <div className="text-xs text-zinc-500 flex items-center justify-between gap-2">
                    <span>
                      Pending: {analyticsData.refundsPending.count} ({formatInr(analyticsData.refundsPending.totalInr)})
                    </span>
                    <button
                      type="button"
                      onClick={() => setActiveTab('policies')}
                      className="text-[#F5B74B] hover:underline"
                    >
                      {analyticsData.openKnowledgeGapsCount} open gaps
                    </button>
                  </div>
                </div>
              </div>

              {/* CSS / SVG Bar Breakdown Grid */}
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
                {/* Tickets per Day SVG/CSS Bar Chart */}
                <div className="bg-[#191B1F] border border-white/[0.08] rounded-xl p-5 space-y-4">
                  <div className="flex items-center justify-between">
                    <h2 className="text-sm font-semibold text-white">Tickets per Day</h2>
                    <span className="text-[11px] text-zinc-400">
                      Amber: Total · Green: Resolved
                    </span>
                  </div>
                  {(() => {
                    const maxDay = Math.max(1, ...analyticsData.ticketsPerDay.map((d) => d.count));
                    return (
                      <div className="h-44 flex items-end gap-2 pt-2">
                        {analyticsData.ticketsPerDay.map((d) => {
                          const totalH = Math.max(4, Math.round((d.count / maxDay) * 120));
                          const resH = Math.round((d.resolved / maxDay) * 120);
                          return (
                            <div
                              key={d.date}
                              className="flex-1 flex flex-col items-center justify-end gap-1 min-w-0"
                              title={`${d.label}: ${d.count} total, ${d.resolved} resolved`}
                            >
                              <span className="text-[10px] font-mono text-zinc-400 tabular-nums">
                                {d.count}
                              </span>
                              <div className="w-full max-w-[24px] flex items-end gap-0.5 justify-center h-[120px]">
                                <div
                                  className="w-2.5 rounded-t bg-[#F5B74B]/80 transition-all"
                                  style={{ height: `${totalH}px` }}
                                />
                                <div
                                  className="w-2.5 rounded-t bg-emerald-400/80 transition-all"
                                  style={{ height: `${resH}px` }}
                                />
                              </div>
                              <span className="text-[9px] font-mono text-zinc-500 truncate w-full text-center">
                                {d.label}
                              </span>
                            </div>
                          );
                        })}
                      </div>
                    );
                  })()}
                </div>

                {/* Tickets by Topic */}
                <div className="bg-[#191B1F] border border-white/[0.08] rounded-xl p-5 space-y-3.5">
                  <h2 className="text-sm font-semibold text-white">Tickets by Topic</h2>
                  {analyticsData.ticketsByTopic.length === 0 ? (
                    <div className="text-xs text-zinc-500">No topic data available.</div>
                  ) : (
                    (() => {
                      const maxTopic = Math.max(1, ...analyticsData.ticketsByTopic.map((x) => x.count));
                      return (
                        <div className="space-y-2.5">
                          {analyticsData.ticketsByTopic.map((item) => (
                            <div key={item.topic} className="space-y-1">
                              <div className="flex items-center justify-between text-xs">
                                <span className="text-zinc-300 truncate">{item.topic}</span>
                                <span className="font-mono text-zinc-400 tabular-nums">{item.count}</span>
                              </div>
                              <div className="h-2 rounded-full bg-[#111214] overflow-hidden">
                                <div
                                  className="h-full rounded-full bg-[#F5B74B]"
                                  style={{ width: `${Math.round((item.count / maxTopic) * 100)}%` }}
                                />
                              </div>
                            </div>
                          ))}
                        </div>
                      );
                    })()
                  )}
                </div>

                {/* Sentiment Distribution */}
                <div className="bg-[#191B1F] border border-white/[0.08] rounded-xl p-5 space-y-3.5">
                  <h2 className="text-sm font-semibold text-white">Sentiment Distribution</h2>
                  {(() => {
                    const entries = [
                      { label: 'Satisfied', count: analyticsData.sentimentDistribution.Satisfied || 0, color: 'bg-emerald-400' },
                      { label: 'Neutral', count: analyticsData.sentimentDistribution.Neutral || 0, color: 'bg-zinc-400' },
                      { label: 'Frustrated', count: analyticsData.sentimentDistribution.Frustrated || 0, color: 'bg-amber-400' },
                      { label: 'Critical', count: analyticsData.sentimentDistribution.Critical || 0, color: 'bg-red-400' },
                    ];
                    const maxSent = Math.max(1, ...entries.map((e) => e.count));
                    return (
                      <div className="space-y-2.5">
                        {entries.map((item) => (
                          <div key={item.label} className="space-y-1">
                            <div className="flex items-center justify-between text-xs">
                              <span className="text-zinc-300">{item.label}</span>
                              <span className="font-mono text-zinc-400 tabular-nums">{item.count}</span>
                            </div>
                            <div className="h-2 rounded-full bg-[#111214] overflow-hidden">
                              <div
                                className={`h-full rounded-full ${item.color}`}
                                style={{ width: `${Math.round((item.count / maxSent) * 100)}%` }}
                              />
                            </div>
                          </div>
                        ))}
                      </div>
                    );
                  })()}
                </div>

                {/* CSAT Distribution */}
                <div className="bg-[#191B1F] border border-white/[0.08] rounded-xl p-5 space-y-3.5">
                  <div className="flex items-center justify-between">
                    <h2 className="text-sm font-semibold text-white">CSAT Star Distribution</h2>
                    <span className="text-xs font-mono text-[#F5B74B]">
                      Avg: {analyticsData.csatAverage != null ? `${analyticsData.csatAverage}/5` : '—'}
                    </span>
                  </div>
                  {(() => {
                    const stars = ['5', '4', '3', '2', '1'];
                    const maxCsat = Math.max(
                      1,
                      ...stars.map((s) => analyticsData.csatDistribution[s] || 0)
                    );
                    return (
                      <div className="space-y-2.5">
                        {stars.map((s) => {
                          const cnt = analyticsData.csatDistribution[s] || 0;
                          return (
                            <div key={s} className="flex items-center gap-3 text-xs">
                              <span className="w-8 font-mono text-zinc-300 shrink-0">{s}★</span>
                              <div className="flex-1 h-2 rounded-full bg-[#111214] overflow-hidden">
                                <div
                                  className="h-full rounded-full bg-[#F5B74B]"
                                  style={{ width: `${Math.round((cnt / maxCsat) * 100)}%` }}
                                />
                              </div>
                              <span className="w-8 text-right font-mono text-zinc-400 tabular-nums">
                                {cnt}
                              </span>
                            </div>
                          );
                        })}
                      </div>
                    );
                  })()}
                </div>
              </div>
            </div>
          )}
        </div>
      ) : activeTab === 'policies' ? (
        <div className="flex-1 overflow-y-auto p-8 max-w-6xl space-y-6">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <h1 className="font-display text-xl font-semibold text-white">
                Company Policies &amp; Knowledge Base
              </h1>
              <p className="mt-1 text-sm text-zinc-400">
                Manage official storefront policies, AI operational rules, and uploaded PDF policy documents in one place. DeskPilot AI and the customer chatbot automatically read and enforce them.
              </p>
            </div>
            <div className="flex items-center gap-3">
              <button
                type="button"
                onClick={() => setActiveTab('inbox')}
                className="px-3.5 py-2 text-xs font-medium text-zinc-200 border border-white/[0.1] rounded-lg hover:bg-white/[0.05]"
              >
                Back to Inbox
              </button>
              <button
                type="button"
                onClick={onViewWebsite}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-medium text-[#141518] bg-[#F5B74B] hover:bg-amber-300 rounded-lg"
              >
                <span>View on Storefront</span>
                <ExternalLink className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>

          {notice && (
            <div className="p-3 bg-emerald-500/10 border border-emerald-500/20 rounded-lg text-xs text-emerald-300">
              {notice}
            </div>
          )}

          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
            {/* Unified Policies + Knowledge Base List */}
            <div className="lg:col-span-7 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3 bg-[#191B1F] border border-white/[0.08] rounded-xl p-3">
                <div className="flex items-center gap-1 bg-[#111214] p-1 rounded-lg">
                  <button
                    type="button"
                    onClick={() => setPolicyFilter('all')}
                    className={`px-3 py-1.5 text-xs font-medium rounded-md transition-colors ${
                      policyFilter === 'all'
                        ? 'bg-white/[0.1] text-white'
                        : 'text-zinc-400 hover:text-zinc-200'
                    }`}
                  >
                    All ({state.companyPolicies.length + state.knowledgeBase.length})
                  </button>
                  <button
                    type="button"
                    onClick={() => setPolicyFilter('company')}
                    className={`px-3 py-1.5 text-xs font-medium rounded-md transition-colors ${
                      policyFilter === 'company'
                        ? 'bg-white/[0.1] text-white'
                        : 'text-zinc-400 hover:text-zinc-200'
                    }`}
                  >
                    Company Policies ({state.companyPolicies.length})
                  </button>
                  <button
                    type="button"
                    onClick={() => setPolicyFilter('kb')}
                    className={`px-3 py-1.5 text-xs font-medium rounded-md transition-colors ${
                      policyFilter === 'kb'
                        ? 'bg-white/[0.1] text-white'
                        : 'text-zinc-400 hover:text-zinc-200'
                    }`}
                  >
                    AI Rules &amp; PDFs ({state.knowledgeBase.length})
                  </button>
                </div>

                <div className="relative flex-1 min-w-[180px]">
                  <Search className="h-3.5 w-3.5 text-zinc-500 absolute left-3 top-1/2 -translate-y-1/2" />
                  <input
                    type="search"
                    value={policySearch}
                    onChange={(e) => setPolicySearch(e.target.value)}
                    placeholder="Filter policies or PDFs..."
                    className="w-full pl-8 pr-3 py-1.5 text-xs bg-[#111214] border border-white/[0.08] rounded-lg text-zinc-200 placeholder:text-zinc-500 focus:outline-none focus:border-[#F5B74B]/60"
                  />
                </div>
              </div>

              {(() => {
                const q = policySearch.trim().toLowerCase();
                const filteredCompany =
                  policyFilter === 'kb'
                    ? []
                    : state.companyPolicies.filter(
                        (p) =>
                          !q ||
                          p.id.toLowerCase().includes(q) ||
                          p.title.toLowerCase().includes(q) ||
                          p.summary.toLowerCase().includes(q) ||
                          p.content.toLowerCase().includes(q)
                      );
                const filteredKb =
                  policyFilter === 'company'
                    ? []
                    : state.knowledgeBase.filter(
                        (a) =>
                          !q ||
                          a.id.toLowerCase().includes(q) ||
                          a.title.toLowerCase().includes(q) ||
                          a.category.toLowerCase().includes(q) ||
                          a.content.toLowerCase().includes(q) ||
                          (a.pdfFileName?.toLowerCase().includes(q) ?? false)
                      );

                if (filteredCompany.length === 0 && filteredKb.length === 0) {
                  return (
                    <div className="bg-[#191B1F] border border-white/[0.08] rounded-xl p-6 text-xs text-zinc-400 text-center">
                      No matching policies or knowledge base rules found.
                    </div>
                  );
                }

                return (
                  <div className="space-y-4">
                    {filteredCompany.length > 0 && (
                      <div className="space-y-3">
                        {policyFilter === 'all' && (
                          <div className="text-[11px] font-medium uppercase tracking-wider text-zinc-500 px-1">
                            Official Storefront &amp; Company Policies
                          </div>
                        )}
                        {filteredCompany.map((pol) => {
                          const isEditing = editingPolicyId === pol.id;
                          return (
                            <div
                              key={pol.id}
                              className="bg-[#191B1F] border border-white/[0.08] rounded-xl p-5 space-y-3"
                            >
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <div className="flex items-center gap-2.5 text-xs">
                                  <span className="font-mono text-[#F5B74B]">
                                    {pol.id}
                                  </span>
                                  <span className="text-zinc-600">·</span>
                                  <span className="text-zinc-400">Company Policy</span>
                                  <span className="text-zinc-600">·</span>
                                  <button
                                    type="button"
                                    onClick={() =>
                                      void onUpdateCompanyPolicy(pol.id, {
                                        enabledForAutomation: !pol.enabledForAutomation,
                                      })
                                    }
                                    className={`font-medium transition-colors ${
                                      pol.enabledForAutomation
                                        ? 'text-emerald-400 hover:text-emerald-300'
                                        : 'text-zinc-500 hover:text-zinc-300'
                                    }`}
                                  >
                                    {pol.enabledForAutomation
                                      ? 'Active in Autonomous AI'
                                      : 'Paused from AI'}
                                  </button>
                                </div>

                                <div className="flex items-center gap-3 text-xs">
                                  <button
                                    type="button"
                                    onClick={() =>
                                      isEditing
                                        ? setEditingPolicyId(null)
                                        : handleStartEditPolicy(pol)
                                    }
                                    className="inline-flex items-center gap-1 text-zinc-400 hover:text-white"
                                  >
                                    <Pencil className="h-3 w-3" />
                                    <span>{isEditing ? 'Cancel' : 'Edit'}</span>
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => void onDeleteCompanyPolicy(pol.id)}
                                    className="text-zinc-500 hover:text-red-400"
                                    title="Delete policy"
                                  >
                                    <Trash2 className="h-3.5 w-3.5" />
                                  </button>
                                </div>
                              </div>

                              {isEditing ? (
                                <div className="space-y-2.5 pt-1">
                                  <input
                                    type="text"
                                    value={editPolicyTitle}
                                    onChange={(e) => setEditPolicyTitle(e.target.value)}
                                    className="w-full px-3 py-2 text-sm font-semibold bg-[#111214] border border-white/[0.12] rounded-lg text-white"
                                  />
                                  <input
                                    type="text"
                                    value={editPolicySummary}
                                    onChange={(e) => setEditPolicySummary(e.target.value)}
                                    placeholder="Short summary"
                                    className="w-full px-3 py-1.5 text-xs bg-[#111214] border border-white/[0.12] rounded-lg text-zinc-300"
                                  />
                                  <textarea
                                    rows={4}
                                    value={editPolicyContent}
                                    onChange={(e) => setEditPolicyContent(e.target.value)}
                                    className="w-full px-3 py-2 text-xs bg-[#111214] border border-white/[0.12] rounded-lg text-zinc-200 leading-relaxed"
                                  />
                                  <div className="flex justify-end">
                                    <button
                                      type="button"
                                      onClick={() => void handleSaveEditPolicy(pol.id)}
                                      className="px-4 py-1.5 text-xs font-semibold text-[#141518] bg-[#F5B74B] hover:bg-amber-300 rounded-lg"
                                    >
                                      Save Policy
                                    </button>
                                  </div>
                                </div>
                              ) : (
                                <>
                                  <div>
                                    <h2 className="text-sm font-semibold text-white">
                                      {pol.title}
                                    </h2>
                                    <div className="text-xs text-zinc-400 mt-0.5">
                                      {pol.summary}
                                    </div>
                                  </div>
                                  <p className="text-xs text-zinc-300 leading-relaxed">
                                    {pol.content}
                                  </p>
                                </>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    )}

                    {filteredKb.length > 0 && (
                      <div className="space-y-3">
                        {policyFilter === 'all' && (
                          <div className="text-[11px] font-medium uppercase tracking-wider text-zinc-500 px-1 pt-2">
                            AI Knowledge Rules &amp; Uploaded Policy PDFs
                          </div>
                        )}
                        {filteredKb.map((a) => {
                          const isEditingKb = editingKbId === a.id;
                          return (
                            <div
                              key={a.id}
                              className="bg-[#191B1F] border border-white/[0.08] rounded-xl p-5 space-y-2.5"
                            >
                              <div className="flex flex-wrap items-center justify-between gap-3">
                                <div className="flex flex-wrap items-center gap-2 min-w-0">
                                  <span className="text-xs font-mono text-[#F5B74B] shrink-0">
                                    {a.id} · {a.category}
                                  </span>
                                  <span
                                    className={`text-[10px] font-mono px-1.5 py-0.5 rounded border ${
                                      (a.version ?? 1) > 1
                                        ? 'border-[#F5B74B]/50 bg-[#F5B74B]/15 text-[#F5B74B]'
                                        : 'border-white/[0.1] bg-white/[0.04] text-zinc-400'
                                    }`}
                                  >
                                    v{a.version ?? 1}
                                  </span>
                                  {a.sourceType === 'pdf' && (
                                    <span className="inline-flex items-center gap-1 text-[11px] font-mono text-sky-300 truncate">
                                      <FileText className="h-3 w-3 shrink-0" />
                                      PDF · {a.pdfFileName || 'policy.pdf'} (
                                      {Math.max(
                                        1,
                                        Math.round((a.pdfSizeBytes || 1024) / 1024)
                                      )}{' '}
                                      KB)
                                    </span>
                                  )}
                                </div>
                                <div className="flex items-center gap-3 shrink-0 text-xs">
                                  {onFetchKbVersions && (
                                    <button
                                      type="button"
                                      onClick={() => void handleToggleVersions(a.id)}
                                      className="inline-flex items-center gap-1 text-[11px] text-zinc-300 hover:text-[#F5B74B] transition-colors"
                                    >
                                      <History className="h-3.5 w-3.5" />
                                      <span>History</span>
                                    </button>
                                  )}
                                  {a.sourceType === 'pdf' && (a.pdfStoredFile || a.pdfFileName) && (
                                    <button
                                      type="button"
                                      onClick={() =>
                                        void handleDownloadPdf(a.id, a.pdfFileName)
                                      }
                                      className="inline-flex items-center gap-1 text-[11px] text-zinc-300 hover:text-[#F5B74B] transition-colors"
                                    >
                                      <Download className="h-3.5 w-3.5" />
                                      View PDF
                                    </button>
                                  )}
                                  <button
                                    type="button"
                                    onClick={() =>
                                      isEditingKb
                                        ? setEditingKbId(null)
                                        : handleStartEditKb(a)
                                    }
                                    className="inline-flex items-center gap-1 text-zinc-400 hover:text-white"
                                  >
                                    <Pencil className="h-3 w-3" />
                                    <span>{isEditingKb ? 'Cancel' : 'Edit'}</span>
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => void onDeleteKb(a.id)}
                                    title="Delete rule"
                                    className="text-zinc-500 hover:text-red-400 transition-colors"
                                  >
                                    <Trash2 className="h-3.5 w-3.5" />
                                  </button>
                                </div>
                              </div>

                              {isEditingKb ? (
                                <div className="space-y-2.5 pt-1">
                                  <input
                                    type="text"
                                    value={editKbTitle}
                                    onChange={(e) => setEditKbTitle(e.target.value)}
                                    className="w-full px-3 py-2 text-sm font-semibold bg-[#111214] border border-white/[0.12] rounded-lg text-white"
                                  />
                                  <select
                                    value={editKbCategory}
                                    onChange={(e) =>
                                      setEditKbCategory(
                                        e.target.value as KnowledgeArticle['category']
                                      )
                                    }
                                    className="w-full px-3 py-1.5 text-xs bg-[#111214] border border-white/[0.12] rounded-lg text-white"
                                  >
                                    <option value="Orders & Shipping">
                                      Orders &amp; Shipping
                                    </option>
                                    <option value="Returns & Exchanges">
                                      Returns &amp; Exchanges
                                    </option>
                                    <option value="Payments & Refunds">
                                      Payments &amp; Refunds
                                    </option>
                                    <option value="Escalation">Escalation</option>
                                    <option value="General Policy">
                                      General Policy
                                    </option>
                                  </select>
                                  <textarea
                                    rows={4}
                                    value={editKbContent}
                                    onChange={(e) => setEditKbContent(e.target.value)}
                                    className="w-full px-3 py-2 text-xs bg-[#111214] border border-white/[0.12] rounded-lg text-zinc-200 leading-relaxed"
                                  />
                                  <div className="flex justify-end">
                                    <button
                                      type="button"
                                      onClick={() => void handleSaveEditKb(a.id)}
                                      className="px-4 py-1.5 text-xs font-semibold text-[#141518] bg-[#F5B74B] hover:bg-amber-300 rounded-lg"
                                    >
                                      Save Rule
                                    </button>
                                  </div>
                                </div>
                              ) : (
                                <>
                                  <div className="text-sm font-semibold text-white">
                                    {a.title}
                                  </div>
                                  {a.summary && a.summary !== a.title && (
                                    <div className="text-xs text-zinc-400">
                                      {a.summary}
                                    </div>
                                  )}
                                  <p className="text-xs text-zinc-300 leading-relaxed whitespace-pre-line">
                                    {a.content}
                                  </p>
                                </>
                              )}

                              {openVersionsKbId === a.id && (
                                <div className="mt-3 pt-3 border-t border-white/[0.08] space-y-2">
                                  <div className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
                                    Version History (Active: v{a.version ?? 1})
                                  </div>
                                  {loadingVersionsId === a.id ? (
                                    <div className="text-xs text-zinc-500 flex items-center gap-1.5">
                                      <Loader2 className="h-3 w-3 animate-spin" />
                                      <span>Loading versions...</span>
                                    </div>
                                  ) : (kbVersionsMap[a.id] ?? []).length === 0 ? (
                                    <div className="text-xs text-zinc-500">No saved versions yet.</div>
                                  ) : (
                                    <div className="space-y-1.5">
                                      {(kbVersionsMap[a.id] ?? []).map((v) => {
                                        const isCurrent = v.version === (a.version ?? 1);
                                        const rbKey = `${a.id}:${v.version}`;
                                        return (
                                          <div
                                            key={v.id}
                                            className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 rounded-lg bg-[#111214] border border-white/[0.06] text-xs"
                                          >
                                            <div className="min-w-0">
                                              <span className="font-mono text-[#F5B74B]">v{v.version}</span>
                                              <span className="text-zinc-500 mx-1.5">·</span>
                                              <span className="text-zinc-300">{v.changeNote || 'Snapshot'}</span>
                                              <span className="text-zinc-500 ml-2 text-[11px]">
                                                by {v.createdBy} · {formatTimeOnly(v.createdAt)}
                                              </span>
                                            </div>
                                            {isCurrent ? (
                                              <span className="text-[11px] font-medium text-emerald-400">
                                                Active
                                              </span>
                                            ) : (
                                              <button
                                                type="button"
                                                disabled={rollingBackVersion === rbKey}
                                                onClick={() => void handleRollbackVersion(a.id, v.version)}
                                                className="px-2.5 py-1 text-[11px] font-medium text-zinc-200 bg-white/[0.06] hover:bg-[#F5B74B] hover:text-[#141518] rounded transition-colors disabled:opacity-50"
                                              >
                                                {rollingBackVersion === rbKey ? 'Restoring...' : 'Restore'}
                                              </button>
                                            )}
                                          </div>
                                        );
                                      })}
                                    </div>
                                  )}
                                </div>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                );
              })()}
            </div>

            {/* Right Column: Knowledge Gaps + PDF Upload (AI Reader) + Unified Policy/Rule Creator */}
            <div className="lg:col-span-5 space-y-5">
              {/* Questions we could not answer (Knowledge Gaps) */}
              <div className="bg-[#191B1F] border border-white/[0.08] rounded-xl p-5 space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-sm font-semibold text-white">
                    <HelpCircle className="h-4 w-4 text-[#F5B74B]" />
                    <span>Questions we could not answer</span>
                  </div>
                  <span className="text-[11px] font-mono text-zinc-400">
                    {kbGaps.filter((g) => g.status === 'open').length} open
                  </span>
                </div>
                {loadingGaps && kbGaps.length === 0 ? (
                  <div className="text-xs text-zinc-500 flex items-center gap-1.5">
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    <span>Checking unanswered questions...</span>
                  </div>
                ) : kbGaps.filter((g) => g.status === 'open').length === 0 ? (
                  <div className="text-xs text-zinc-500">
                    No open knowledge gaps. All recent questions matched existing policy docs.
                  </div>
                ) : (
                  <div className="space-y-2.5 max-h-72 overflow-y-auto pr-1">
                    {kbGaps
                      .filter((g) => g.status === 'open')
                      .map((gap) => (
                        <div
                          key={gap.id}
                          className="p-3 rounded-lg bg-[#111214] border border-white/[0.06] space-y-2"
                        >
                          <div className="flex items-start justify-between gap-2">
                            <p className="text-xs text-zinc-200 font-medium leading-snug">
                              {gap.question}
                            </p>
                            <span className="font-mono text-[10px] px-1.5 py-0.5 rounded bg-[#F5B74B]/15 text-[#F5B74B] shrink-0">
                              {gap.count}×
                            </span>
                          </div>
                          <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-zinc-500">
                            <span>
                              {gap.language.toUpperCase()}
                              {gap.ticketId ? ` · ${gap.ticketId}` : ''} · {formatTimeOnly(gap.lastSeen)}
                            </span>
                            <div className="flex items-center gap-2">
                              <button
                                type="button"
                                onClick={() => handleCreateArticleFromGap(gap)}
                                className="text-[#F5B74B] hover:underline font-medium"
                              >
                                Create article
                              </button>
                              <button
                                type="button"
                                onClick={() => void handleDismissGap(gap.id)}
                                className="text-zinc-400 hover:text-zinc-200"
                              >
                                Dismiss
                              </button>
                            </div>
                          </div>
                        </div>
                      ))}
                  </div>
                )}
              </div>

              <form
                onSubmit={handleUploadPdfSubmit}
                className="bg-[#191B1F] border border-[#F5B74B]/30 rounded-xl p-5 space-y-3.5"
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-sm font-semibold text-white">
                    <Upload className="h-4 w-4 text-[#F5B74B]" />
                    <span>Upload Store Policy PDF</span>
                  </div>
                  <span className="text-[11px] font-mono text-[#F5B74B]">
                    Gemini AI Reader
                  </span>
                </div>
                <p className="text-xs text-zinc-400 leading-relaxed">
                  Gemini reads your PDF policy document, extracts actionable rules, and inspects the original PDF whenever detailed clauses are needed.
                </p>

                <label className="block cursor-pointer rounded-lg border border-dashed border-white/[0.16] hover:border-[#F5B74B]/60 bg-[#111214] p-3.5 transition-colors">
                  <input
                    ref={pdfInputRef}
                    type="file"
                    accept=".pdf,application/pdf"
                    onChange={(e) => {
                      const nextFile = e.target.files?.[0] ?? null;
                      setPdfFile(nextFile);
                      setPdfUploadError(null);
                    }}
                    className="sr-only"
                  />
                  <div className="flex items-center gap-3">
                    <div className="w-8 h-8 rounded-lg bg-[#F5B74B]/10 text-[#F5B74B] flex items-center justify-center shrink-0">
                      <FileText className="h-4 w-4" />
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="text-xs font-medium text-zinc-200 truncate">
                        {pdfFile
                          ? pdfFile.name
                          : 'Choose a store policy PDF file'}
                      </div>
                      <div className="text-[11px] text-zinc-500">
                        {pdfFile
                          ? `${Math.max(1, Math.round(pdfFile.size / 1024))} KB · Ready for Gemini ingestion`
                          : 'PDF format up to 10 MB'}
                      </div>
                    </div>
                  </div>
                </label>

                <input
                  type="text"
                  value={pdfTitleHint}
                  onChange={(e) => setPdfTitleHint(e.target.value)}
                  placeholder="Optional title override (auto-detected if blank)"
                  className="w-full px-3 py-2 text-xs bg-[#111214] border border-white/[0.1] rounded-lg text-white placeholder:text-zinc-500"
                />

                <select
                  value={pdfCategoryHint}
                  onChange={(e) =>
                    setPdfCategoryHint(
                      e.target.value as '' | KnowledgeArticle['category']
                    )
                  }
                  className="w-full px-3 py-2 text-xs bg-[#111214] border border-white/[0.1] rounded-lg text-white"
                >
                  <option value="">Category: Auto-detect by Gemini</option>
                  <option value="Orders & Shipping">Orders &amp; Shipping</option>
                  <option value="Returns & Exchanges">Returns &amp; Exchanges</option>
                  <option value="Payments & Refunds">Payments &amp; Refunds</option>
                  <option value="Escalation">Escalation</option>
                  <option value="General Policy">General Policy</option>
                </select>

                {pdfUploadError && (
                  <div className="px-3 py-2 rounded-lg bg-red-500/10 border border-red-500/30 text-xs text-red-300">
                    {pdfUploadError}
                  </div>
                )}

                <button
                  type="submit"
                  disabled={uploadingPdf || !pdfFile}
                  className="w-full py-2.5 text-xs font-semibold text-[#141518] bg-[#F5B74B] hover:bg-amber-300 disabled:opacity-50 rounded-lg inline-flex items-center justify-center gap-2 transition-colors"
                >
                  {uploadingPdf ? (
                    <>
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      Gemini AI is reading PDF...
                    </>
                  ) : (
                    <>
                      <Sparkles className="h-3.5 w-3.5" />
                      Upload &amp; Read PDF with Gemini
                    </>
                  )}
                </button>
              </form>

              <div className="bg-[#191B1F] border border-white/[0.08] rounded-xl p-5 space-y-4">
                <div className="flex items-center justify-between gap-2">
                  <h2 className="text-sm font-semibold text-white">
                    Add Written Policy or Rule
                  </h2>
                  <div className="grid grid-cols-2 p-0.5 bg-[#111214] rounded-lg border border-white/[0.08] text-[11px]">
                    <button
                      type="button"
                      onClick={() => setCreatePolicyMode('company')}
                      className={`px-2.5 py-1 rounded-md font-medium transition-colors ${
                        createPolicyMode === 'company'
                          ? 'bg-white/[0.12] text-white'
                          : 'text-zinc-400 hover:text-zinc-200'
                      }`}
                    >
                      Company Policy
                    </button>
                    <button
                      type="button"
                      onClick={() => setCreatePolicyMode('kb')}
                      className={`px-2.5 py-1 rounded-md font-medium transition-colors ${
                        createPolicyMode === 'kb'
                          ? 'bg-white/[0.12] text-white'
                          : 'text-zinc-400 hover:text-zinc-200'
                      }`}
                    >
                      AI Rule
                    </button>
                  </div>
                </div>

                {createPolicyMode === 'company' ? (
                  <form
                    onSubmit={handleCreateCompanyPolicySubmit}
                    className="space-y-3.5"
                  >
                    <p className="text-xs text-zinc-400">
                      Published on the Storefront &amp; enforced automatically by DeskPilot AI.
                    </p>
                    <div>
                      <label className="block text-[11px] font-medium text-zinc-400 mb-1">
                        Policy Title
                      </label>
                      <input
                        type="text"
                        required
                        value={newPolicyTitle}
                        onChange={(e) => setNewPolicyTitle(e.target.value)}
                        placeholder="e.g. GIFT CARD POLICY or EXCHANGE SLA"
                        className="w-full px-3 py-2 text-xs bg-[#111214] border border-white/[0.1] rounded-lg text-white"
                      />
                    </div>

                    <div>
                      <label className="block text-[11px] font-medium text-zinc-400 mb-1">
                        Short Summary
                      </label>
                      <input
                        type="text"
                        value={newPolicySummary}
                        onChange={(e) => setNewPolicySummary(e.target.value)}
                        placeholder="1-line overview for storefront & admin"
                        className="w-full px-3 py-2 text-xs bg-[#111214] border border-white/[0.1] rounded-lg text-white"
                      />
                    </div>

                    <div>
                      <label className="block text-[11px] font-medium text-zinc-400 mb-1">
                        Policy Details &amp; Automated Rules
                      </label>
                      <textarea
                        rows={4}
                        required
                        value={newPolicyContent}
                        onChange={(e) => setNewPolicyContent(e.target.value)}
                        placeholder="Write exact eligibility windows, refund rules, and instructions for the automated AI system..."
                        className="w-full px-3 py-2 text-xs bg-[#111214] border border-white/[0.1] rounded-lg text-white leading-relaxed"
                      />
                    </div>

                    <label className="flex items-center gap-2 text-xs text-zinc-300 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={newPolicyEnabled}
                        onChange={(e) => setNewPolicyEnabled(e.target.checked)}
                        className="rounded border-white/20 bg-[#111214]"
                      />
                      <span>Enable immediately for automated Gemini responses</span>
                    </label>

                    <button
                      type="submit"
                      disabled={savingCompanyPolicy}
                      className="w-full py-2.5 text-xs font-semibold text-[#141518] bg-[#F5B74B] hover:bg-amber-300 rounded-lg disabled:opacity-50"
                    >
                      {savingCompanyPolicy ? 'Adding Policy...' : 'Add Company Policy'}
                    </button>
                  </form>
                ) : (
                  <form onSubmit={handleCreateKbSubmit} className="space-y-3.5">
                    <p className="text-xs text-zinc-400">
                      Operational playbook rule searched by DeskPilot AI during tool execution.
                    </p>
                    <input
                      ref={kbTitleInputRef}
                      type="text"
                      required
                      value={kbTitle}
                      onChange={(e) => setKbTitle(e.target.value)}
                      placeholder="Rule title"
                      className="w-full px-3 py-2 text-xs bg-[#111214] border border-white/[0.1] rounded-lg text-white placeholder:text-zinc-500"
                    />
                    <select
                      value={kbCategory}
                      onChange={(e) =>
                        setKbCategory(e.target.value as KnowledgeArticle['category'])
                      }
                      className="w-full px-3 py-2 text-xs bg-[#111214] border border-white/[0.1] rounded-lg text-white"
                    >
                      <option value="Orders & Shipping">Orders &amp; Shipping</option>
                      <option value="Returns & Exchanges">Returns &amp; Exchanges</option>
                      <option value="Payments & Refunds">Payments &amp; Refunds</option>
                      <option value="Escalation">Escalation</option>
                      <option value="General Policy">General Policy</option>
                    </select>
                    <textarea
                      rows={4}
                      required
                      value={kbContent}
                      onChange={(e) => setKbContent(e.target.value)}
                      placeholder="Exact instructions for DeskPilot AI..."
                      className="w-full px-3 py-2 text-xs bg-[#111214] border border-white/[0.1] rounded-lg text-white placeholder:text-zinc-500"
                    />
                    <button
                      type="submit"
                      className="w-full py-2.5 text-xs font-semibold text-zinc-100 bg-white/[0.08] hover:bg-white/[0.14] rounded-lg transition-colors"
                    >
                      Add AI Knowledge Rule
                    </button>
                  </form>
                )}
              </div>
            </div>
          </div>
        </div>
      ) : activeTab === 'automation' ? (
        <div className="flex-1 overflow-y-auto p-8 max-w-4xl space-y-6">
          <div className="flex items-center justify-between">
            <div>
              <h1 className="font-display text-xl font-semibold text-white">
                Deploy &amp; Automate Gemini Responses
              </h1>
              <p className="mt-1 text-sm text-zinc-400">
                Run DeskPilot AI autonomously at maximum speed—no admin waiting required except when urgent or critical conditions occur.
              </p>
            </div>
            <button
              type="button"
              onClick={onViewWebsite}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-medium text-zinc-200 border border-white/[0.1] rounded-lg hover:bg-white/[0.05]"
            >
              <span>Test on Storefront</span>
              <ExternalLink className="h-3.5 w-3.5" />
            </button>
          </div>

          {notice && (
            <div className="p-3 bg-emerald-500/10 border border-emerald-500/20 rounded-lg text-xs text-emerald-300">
              {notice}
            </div>
          )}

          <form
            onSubmit={handleSavePolicyForm}
            className="bg-[#191B1F] border border-white/[0.08] rounded-xl p-6 space-y-6"
          >
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <button
                type="button"
                onClick={() =>
                  setPolicyForm({ ...policyForm, autoDeployEnabled: true })
                }
                className={`text-left p-4 rounded-xl border transition-colors ${
                  policyForm.autoDeployEnabled
                    ? 'border-[#F5B74B] bg-[#F5B74B]/10'
                    : 'border-white/[0.08] hover:border-white/[0.2]'
                }`}
              >
                <div className="text-sm font-semibold text-white">
                  Deploy Automated Responses
                </div>
                <p className="mt-1 text-xs text-zinc-400">
                  Gemini inspects orders, executes safe actions, and replies directly to customers on the storefront in real time.
                </p>
              </button>

              <button
                type="button"
                onClick={() =>
                  setPolicyForm({ ...policyForm, autoDeployEnabled: false })
                }
                className={`text-left p-4 rounded-xl border transition-colors ${
                  !policyForm.autoDeployEnabled
                    ? 'border-[#F5B74B] bg-[#F5B74B]/10'
                    : 'border-white/[0.08] hover:border-white/[0.2]'
                }`}
              >
                <div className="text-sm font-semibold text-white">
                  Draft &amp; Approve Mode
                </div>
                <p className="mt-1 text-xs text-zinc-400">
                  Gemini prepares an AI Suggested Reply in the right inspector for Priya S. to Approve &amp; send.
                </p>
              </button>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
              <div>
                <label className="block text-xs font-medium text-zinc-300 mb-1.5">
                  Auto-Refund Cap (INR)
                </label>
                <input
                  type="number"
                  min={0}
                  step={100}
                  value={policyForm.autoRefundLimitInr}
                  onChange={(e) =>
                    setPolicyForm({
                      ...policyForm,
                      autoRefundLimitInr: Number(e.target.value) || 0,
                    })
                  }
                  className="w-full px-3 py-2 text-sm font-mono tabular-nums bg-[#111214] border border-white/[0.1] rounded-lg text-white"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-zinc-300 mb-1.5">
                  Gemini Reasoning Depth
                </label>
                <select
                  value={policyForm.thinkingLevel}
                  onChange={(e) =>
                    setPolicyForm({
                      ...policyForm,
                      thinkingLevel: e.target.value as AgentPolicyConfig['thinkingLevel'],
                    })
                  }
                  className="w-full px-3 py-2 text-sm bg-[#111214] border border-white/[0.1] rounded-lg text-white"
                >
                  <option value="LOW">Low (Fastest)</option>
                  <option value="MEDIUM">Medium (Balanced)</option>
                  <option value="HIGH">High (Deep Verification)</option>
                </select>
              </div>
            </div>

            <div>
              <label className="block text-xs font-medium text-zinc-300 mb-1.5">
                Brand Voice
              </label>
              <textarea
                rows={2}
                value={policyForm.brandVoice}
                onChange={(e) =>
                  setPolicyForm({ ...policyForm, brandVoice: e.target.value })
                }
                className="w-full px-3 py-2 text-sm bg-[#111214] border border-white/[0.1] rounded-lg text-white"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-zinc-300 mb-1.5">
                Human Escalation Policy
              </label>
              <textarea
                rows={2}
                value={policyForm.escalationRules}
                onChange={(e) =>
                  setPolicyForm({
                    ...policyForm,
                    escalationRules: e.target.value,
                  })
                }
                className="w-full px-3 py-2 text-sm bg-[#111214] border border-white/[0.1] rounded-lg text-white"
              />
            </div>

            <div className="flex justify-end">
              <button
                type="submit"
                disabled={savingPolicy}
                className="px-5 py-2 text-xs font-semibold text-[#141518] bg-[#F5B74B] hover:bg-amber-300 rounded-lg"
              >
                {savingPolicy ? 'Saving...' : 'Save & Deploy Configuration'}
              </button>
            </div>
          </form>
        </div>
      ) : (
        <div className="flex-1 overflow-y-auto p-8 space-y-6">
          <div>
            <h1 className="font-display text-xl font-semibold text-white">
              D2C Orders &amp; Payment Ledger
            </h1>
            <p className="mt-1 text-sm text-zinc-400">
              Live storefront orders updated automatically by Gemini tools.
            </p>
          </div>
          <div className="bg-[#191B1F] border border-white/[0.08] rounded-xl overflow-hidden">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-white/[0.08] text-xs text-zinc-400">
                  <th className="py-3 px-4">Order ID</th>
                  <th className="py-3 px-4">Customer</th>
                  <th className="py-3 px-4">Items</th>
                  <th className="py-3 px-4">Payment Status</th>
                  <th className="py-3 px-4">Order Status</th>
                  <th className="py-3 px-4 text-right">Amount</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/[0.06] text-xs">
                {state.orders.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="py-8 px-4 text-center text-zinc-500">
                      No orders found yet.
                    </td>
                  </tr>
                ) : (
                  state.orders.map((o) => (
                  <tr key={o.id} className="hover:bg-white/[0.02]">
                    <td className="py-3 px-4 font-mono font-medium text-[#F5B74B]">
                      {o.id}
                    </td>
                    <td className="py-3 px-4">
                      <div className="text-zinc-100 font-medium">{o.customerName}</div>
                      <div className="text-zinc-500">{o.customerEmail}</div>
                    </td>
                    <td className="py-3 px-4 text-zinc-300">
                      {o.items
                        .map((i) => `${i.name} (${i.size}) × ${i.quantity}`)
                        .join(', ')}
                    </td>
                    <td
                      className={`py-3 px-4 font-medium ${
                        o.paymentStatus === 'Duplicate Charge' ||
                        o.paymentStatus.includes('Pending')
                          ? 'text-amber-400'
                          : o.paymentStatus === 'Refunded'
                          ? 'text-sky-400'
                          : 'text-emerald-400'
                      }`}
                    >
                      {o.paymentStatus}
                    </td>
                    <td className="py-3 px-4 text-zinc-300">{o.orderStatus}</td>
                    <td className="py-3 px-4 text-right font-mono tabular-nums text-zinc-100">
                      {formatInr(o.totalInr)}
                    </td>
                  </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
};
