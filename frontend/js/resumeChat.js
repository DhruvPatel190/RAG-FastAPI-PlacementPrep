import { showToast, $, setLoading, requireAuth, api } from './utils.js';
import { resumeApi } from './api.js';

const chatForm = $('#resume-chat-form');
const chatInput = $('#resume-chat-input');
const chatThread = $('#resume-chat-thread');
const resumeSelect = $('#resume-chat-select');

let messages = [];
let currentConversationId = null;
let isNewConversation = false;

function formatMessage(message, isUser) {
    const bubbleClass = isUser ? 'chat-bubble-user' : 'chat-bubble-assistant';
    return `
    <div class="chat-bubble ${bubbleClass}">
      <div class="chat-bubble-role">${isUser ? 'You' : 'Coach'}</div>
      <div class="chat-bubble-text">${message.replace(/\n/g, '<br/>')}</div>
    </div>`;
}

function setSummary(summary = {}) {
    const strengthsEl = document.getElementById('summary-strengths');
    const weaknessesEl = document.getElementById('summary-weaknesses');
    const skillsEl = document.getElementById('summary-skills');
    if (!strengthsEl || !weaknessesEl || !skillsEl) return;

    strengthsEl.innerHTML = (summary.strengths || []).map(s => `<li>${s}</li>`).join('') || '<li>—</li>';
    weaknessesEl.innerHTML = (summary.weaknesses || []).map(s => `<li>${s}</li>`).join('') || '<li>—</li>';
    skillsEl.innerHTML = (summary.skillsToLearn || []).map(s => `<li>${s}</li>`).join('') || '<li>—</li>';
}

function appendMessage(message, isUser) {
    if (!chatThread) return;
    chatThread.innerHTML += formatMessage(message, isUser);
    chatThread.scrollTop = chatThread.scrollHeight;
}

async function loadConversations(resumeId, autoLoadLast = false) {
    const sel = document.getElementById('resume-chat-conversations');
    if (!sel) return;

    try {
        let res;
        if (resumeApi && typeof resumeApi.getConversations === 'function') {
            res = await resumeApi.getConversations(resumeId);
        } else {
            res = await api.get(`/chat/conversations${resumeId ? '?resumeId=' + resumeId : ''}`);
        }

        const conversations = res.conversations || [];
        sel.innerHTML = '';

        if (conversations.length === 0) {
            const emptyOpt = document.createElement('option');
            emptyOpt.value = '';
            emptyOpt.text = 'No conversations available';
            emptyOpt.disabled = true;
            sel.appendChild(emptyOpt);
            return;
        }

        let stored = null;
        try { stored = localStorage.getItem('resume_chat_conv'); } catch (err) { stored = null; }
        let storedValid = false;

        conversations.forEach((conv) => {
            const opt = document.createElement('option');
            opt.value = String(conv.id);
            const when = conv.updated_at ? new Date(conv.updated_at).toLocaleString() : 'Unknown';
            opt.text = `#${conv.id} — ${conv.resume_id ? 'Resume ' + conv.resume_id : 'General'} — ${when}`;
            sel.appendChild(opt);
            if (stored && String(conv.id) === String(stored)) {
                storedValid = true;
            }
        });

        if (stored && storedValid) {
            sel.value = String(stored);
            currentConversationId = String(stored);
            if (autoLoadLast) {
                await loadConversation(stored);
            }
        } else if (autoLoadLast && conversations.length > 0) {
            sel.value = String(conversations[0].id);
            currentConversationId = String(conversations[0].id);
            await loadConversation(conversations[0].id);
        }
    } catch (err) {
        console.error('Failed loading conversations', err);
        showToast('Unable to load conversations.', 'error');
    }
}

async function loadConversation(id) {
    const sel = document.getElementById('resume-chat-conversations');
    if (sel) sel.value = String(id);

    try {
        let res;
        if (resumeApi && typeof resumeApi.getConversation === 'function') {
            res = await resumeApi.getConversation(id);
        } else {
            res = await api.get(`/chat/conversation/${id}`);
        }

        if (!res.conversation) {
            showToast('Conversation not found.', 'error');
            return;
        }

        const conv = res.conversation;
        messages = [];
        if (chatThread) chatThread.innerHTML = '';

        if (!conv.messages || conv.messages.length === 0) {
            appendMessage('No previous messages in this conversation.', false);
        } else {
            for (const msg of conv.messages) {
                messages.push({ role: msg.role, content: msg.content });
                appendMessage(msg.content, msg.role === 'user');
            }
        }

        currentConversationId = String(conv.id);
        isNewConversation = false;
        try { localStorage.setItem('resume_chat_conv', String(conv.id)); } catch (_) {}

        await setSummaryFromConversation(currentConversationId);
    } catch (err) {
        console.error('Failed to load conversation', err);
        showToast('Failed to load conversation.', 'error');
    }
}

async function setSummaryFromConversation(convId) {
    if (!convId) return;
    try {
        let res;
        if (resumeApi && typeof resumeApi.regenerateSummary === 'function') {
            res = await resumeApi.regenerateSummary(convId);
        } else {
            res = await api.post(`/chat/conversation/${convId}/regenerate-summary`);
        }
        setSummary(res.summary || {});
    } catch (err) {
        console.error('Failed to update summary from conversation', err);
    }
}

async function submitChat(query) {
    const resumeId = resumeSelect?.value || undefined;
    messages.push({ role: 'user', content: query });
    appendMessage(query, true);

    setLoading(chatForm.querySelector('button'), true, 'Thinking…');
    try {
        const payload = {
            query,
            messages,
            conversationId: currentConversationId || undefined,
            startNewConversation: isNewConversation || undefined,
        };
        if (resumeId) payload.resumeId = resumeId;

        let res;
        if (resumeApi && typeof resumeApi.chatResume === 'function') {
            res = await resumeApi.chatResume(payload);
        } else {
            res = await api.post('/chat/resume-coach', payload);
        }

        const assistantText = res.response || '';
        messages.push({ role: 'assistant', content: assistantText });
        appendMessage(assistantText, false);

        setSummary(res.summary || {});

        if (res.conversationId) {
            currentConversationId = String(res.conversationId);
            isNewConversation = false;
            try { localStorage.setItem('resume_chat_conv', currentConversationId); } catch (_) {}
            await loadConversations(resumeId, false);
        }
    } catch (err) {
        console.error('Resume chat failed', err);
        showToast(err.message || 'Unable to get a resume coach response.', 'error');
    } finally {
        setLoading(chatForm.querySelector('button'), false, 'Send');
    }
}

export async function initResumeChat() {
    await requireAuth();
    if (!chatForm || !chatInput || !chatThread) return;

    try {
        const active = await resumeApi.getActive();
        const resume = active?.resume || null;

        if (resumeSelect) {
            resumeSelect.innerHTML = '';
            if (resume) {
                const option = document.createElement('option');
                option.value = String(resume.id);
                option.text = resume.originalName || 'Active resume';
                resumeSelect.appendChild(option);
            } else {
                const option = document.createElement('option');
                option.value = '';
                option.text = 'No active resume found';
                option.disabled = true;
                resumeSelect.appendChild(option);
            }

            resumeSelect.addEventListener('change', async () => {
                currentConversationId = null;
                messages = [];
                if (chatThread) chatThread.innerHTML = '';
                setSummary({});
                await loadConversations(resumeSelect.value || undefined, false);
            });
        }

        await loadConversations(resume?.id, true);
    } catch (err) {
        console.error('Failed initializing resume chat', err);
        showToast('Unable to initialize resume chat. Please refresh.', 'error');
    }

    chatForm.addEventListener('submit', async (event) => {
        event.preventDefault();
        const query = chatInput.value.trim();
        if (!query) {
            showToast('Please enter a question or request.', 'warning');
            return;
        }
        chatInput.value = '';
        await submitChat(query);
    });

    document.getElementById('load-conversation')?.addEventListener('click', async () => {
        const sel = document.getElementById('resume-chat-conversations');
        const id = sel?.value;
        if (!id) return showToast('Select a conversation to load.', 'warning');
        await loadConversation(id);
    });

    document.getElementById('new-conversation')?.addEventListener('click', async () => {
        currentConversationId = null;
        messages = [];
        isNewConversation = true;
        if (chatThread) chatThread.innerHTML = '';
        setSummary({});
        showToast('New chat started. Your next message will create a fresh conversation.', 'success');
    });

    document.getElementById('regenerate-summary')?.addEventListener('click', async () => {
        if (!currentConversationId) return showToast('Load a conversation first.', 'warning');
        setLoading(document.getElementById('regenerate-summary'), true, 'Generating...');
        try {
            await setSummaryFromConversation(currentConversationId);
        } finally {
            setLoading(document.getElementById('regenerate-summary'), false, 'Regenerate summary');
        }
    });

    document.getElementById('regenerate-summary-top')?.addEventListener('click', async () => {
        if (!currentConversationId) return showToast('Load a conversation first.', 'warning');
        setLoading(document.getElementById('regenerate-summary-top'), true, 'Generating...');
        try {
            await setSummaryFromConversation(currentConversationId);
        } finally {
            setLoading(document.getElementById('regenerate-summary-top'), false, 'Regenerate summary');
        }
    });
}
