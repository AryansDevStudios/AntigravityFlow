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

  function _decodeHtmlEntities(str) {
    return String(str || '')
      .replace(/&#x([0-9a-f]+);?/gi, (_, hex) => {
        const code = parseInt(hex, 16);
        return (code >= 0 && code <= 0x10ffff) ? String.fromCodePoint(code) : '';
      })
      .replace(/&#(\d+);?/g, (_, dec) => {
        const code = parseInt(dec, 10);
        return (code >= 0 && code <= 0x10ffff) ? String.fromCodePoint(code) : '';
      })
      .replace(/&colon;/gi, ':')
      .replace(/&tab;/gi, '')
      .replace(/&newline;/gi, '');
  }

  function _isDangerousUri(rawVal) {
    const decoded = _decodeHtmlEntities(rawVal).replace(/[\u0000-\u0020\u007f]+/g, '');
    return /^(?:javascript|vbscript|data):/i.test(decoded);
  }

  function sanitizeHtmlBasic(html) {
    if (!html) return '';
    let out = String(html);
    for (let pass = 0; pass < 3; pass++) {
      const prev = out;
      out = out
        .replace(/<(script|iframe|object|style)\b[^>]*>[\s\S]*?<\/\1\s*>/gi, '')
        .replace(/<\/?(script|iframe|object|embed|meta|base|link|style)\b[^>]*\/?>/gi, '')
        .replace(/([\s/"'])(?:on[a-z]+|formaction)\s*=\s*(?:"[^"]*"|'[^']*'|[^\s"'=<>`]+)/gi, '$1')
        .replace(/([\s/"'])(href|src|formaction)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+))/gi, (match, lead, attr, dq, sq, uq) => {
          const val = dq !== undefined ? dq : (sq !== undefined ? sq : (uq || ''));
          if (_isDangerousUri(val)) {
            const q = dq !== undefined ? '"' : (sq !== undefined ? "'" : '"');
            return `${lead}${attr}=${q}#${q}`;
          }
          return match;
        });
      if (out === prev) break;
    }
    return out;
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
