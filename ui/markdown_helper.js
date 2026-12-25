/**
 * Shared safe Markdown, LaTeX math, table wrapper, and syntax highlighting helpers
 * used by both ui/assistant.html (floating AI) and ui/index.html (in-app AI Chat).
 */
(function (global) {
  'use strict';

  function escapeHtml(str) {
    if (!str) return '';
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#039;');
  }

  function sanitizeHtmlBasic(html) {
    if (!html) return '';
    return String(html)
      .replace(/<script[\s\S]*?>[\s\S]*?<\/script>/gi, '')
      .replace(/<(iframe|object|embed)\b[\s\S]*?<\/\1>/gi, '')
      .replace(/\son[a-z]+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)/gi, '')
      .replace(/(href|src)\s*=\s*(["'])\s*javascript:[^"']*\2/gi, '$1=$2#$2');
  }

  function parseMarkdownWithMath(rawText) {
    if (!rawText) return '';
    if (!global.marked) return escapeHtml(rawText).replace(/\n/g, '<br>');
    const codeTokens = [];
    const mathTokens = [];
    let protectedText = String(rawText).replace(/(```[\s\S]*?```|`[^`\n]+`)/g, (m) => {
      const idx = codeTokens.push(m) - 1;
      return `%%AGCODE${idx}%%`;
    });
    protectedText = protectedText.replace(/(\$\$[\s\S]+?\$\$|\\\[[\s\S]+?\\\]|\\\([\s\S]+?\\\)|\$(?!\s)([^\$\n]+?)(?<!\s)\$)/g, (m) => {
      const idx = mathTokens.push(m) - 1;
      return `%%AGMATH${idx}%%`;
    });
    protectedText = protectedText.replace(/%%AGCODE(\d+)%%/g, (_, idx) => codeTokens[Number(idx)] || '');
    let html = global.marked.parse(protectedText);
    html = sanitizeHtmlBasic(html);
    html = html.replace(/%%AGMATH(\d+)%%/g, (_, idx) => escapeHtml(mathTokens[Number(idx)] || ''));
    return html;
  }

  function renderMath(container) {
    if (!global.renderMathInElement || !container) return;
    try {
      global.renderMathInElement(container, {
        delimiters: [
          { left: '$$', right: '$$', display: true },
          { left: '$', right: '$', display: false },
          { left: '\\(', right: '\\)', display: false },
          { left: '\\[', right: '\\]', display: true }
        ],
        throwOnError: false
      });
    } catch (_) {}
  }

  function enhanceTables(container) {
    if (!container) return;
    container.querySelectorAll('table').forEach((table) => {
      if (table.parentElement && table.parentElement.classList.contains('table-scroll-wrapper')) return;
      const wrapper = document.createElement('div');
      wrapper.className = 'table-scroll-wrapper custom-scroll';
      table.parentNode.insertBefore(wrapper, table);
      wrapper.appendChild(table);
    });
  }

  function highlightCode(rawCode, _lang) {
    if (!rawCode) return '';
    const tokenRegex = /(\/\/.*$|#.*$|\/\*[\s\S]*?\*\/)|("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)|(\b(?:def|class|return|import|from|as|if|elif|else|for|while|try|except|finally|with|raise|yield|lambda|pass|break|continue|async|await|function|const|let|var|new|this|throw|catch|typeof|instanceof|switch|case|default|export|extends|Select-Object|Get-Process|Start-Process|Stop-Process|Where-Object|Set-Item|Get-Item|select|from|where|insert|delete|update)\b)|(\b(?:true|false|True|False|None|null|nil|undefined)\b)|(\b\d+(?:\.\d+)?\b)|(\b[a-zA-Z_]\w*(?=\s*\())/gm;
    let result = '';
    let lastIndex = 0;
    let match;
    while ((match = tokenRegex.exec(rawCode)) !== null) {
      result += escapeHtml(rawCode.slice(lastIndex, match.index));
      if (match[1]) {
        result += `<span style="color: #71717a; font-style: italic;">${escapeHtml(match[1])}</span>`;
      } else if (match[2]) {
        result += `<span style="color: #86efac;">${escapeHtml(match[2])}</span>`;
      } else if (match[3]) {
        result += `<span style="color: #fbbf24; font-weight: 600;">${escapeHtml(match[3])}</span>`;
      } else if (match[4]) {
        result += `<span style="color: #c4b5fd; font-weight: 500;">${escapeHtml(match[4])}</span>`;
      } else if (match[5]) {
        result += `<span style="color: #fbcfe8;">${escapeHtml(match[5])}</span>`;
      } else if (match[6]) {
        result += `<span style="color: #7dd3fc;">${escapeHtml(match[6])}</span>`;
      }
      lastIndex = tokenRegex.lastIndex;
    }
    result += escapeHtml(rawCode.slice(lastIndex));
    return result;
  }

  global.AGMarkdown = {
    escapeHtml,
    sanitizeHtmlBasic,
    parseMarkdownWithMath,
    renderMath,
    enhanceTables,
    highlightCode,
  };
})(window);
