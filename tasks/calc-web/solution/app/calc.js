// Scientific calculator: entries -> tokens -> recursive-descent parser. No eval.
(() => {
  const display = document.querySelector('[data-testid="display"]');
  const modeEl = document.querySelector('[data-testid="mode"]');
  let entries = [];          // what the user has entered, one item per key
  let degrees = true;
  let justEvaluated = false;
  let errored = false;

  const SHOW = { pow: '^', fact: '!', lp: '(', rp: ')', pi: 'π', e: 'e' };
  const FNS = ['sin', 'cos', 'tan', 'log', 'ln', 'sqrt'];
  const FN_SHOW = { sqrt: '√(' };

  function render(text) {
    if (text !== undefined) { display.textContent = text; return; }
    const s = entries.map(e => e.t === 'd' || e.t === 'num' || e.t === 'op' ? e.v
      : e.t === 'fn' ? (FN_SHOW[e.v] || e.v + '(') : e.t === 'const' ? SHOW[e.v] : SHOW[e.t]).join('');
    display.textContent = s || '0';
  }

  class CalcError extends Error {}

  function lex() {
    const toks = [];
    for (let i = 0; i < entries.length; i++) {
      const e = entries[i];
      if (e.t === 'd') {
        let s = '';
        while (i < entries.length && entries[i].t === 'd') s += entries[i++].v;
        i--;
        if (!/^(\d+\.?\d*|\.\d+)$/.test(s)) throw new CalcError('bad number');
        toks.push({ k: 'num', v: parseFloat(s) });
      } else if (e.t === 'num') toks.push({ k: 'num', v: parseFloat(e.v) });
      else if (e.t === 'const') toks.push({ k: 'num', v: e.v === 'pi' ? Math.PI : Math.E });
      else if (e.t === 'fn') { toks.push({ k: 'fn', v: e.v }); toks.push({ k: '(' }); }
      else if (e.t === 'op') toks.push({ k: e.v });
      else if (e.t === 'pow') toks.push({ k: '^' });
      else if (e.t === 'fact') toks.push({ k: '!' });
      else if (e.t === 'lp') toks.push({ k: '(' });
      else if (e.t === 'rp') toks.push({ k: ')' });
    }
    return toks;
  }

  function parse(toks) {
    let p = 0;
    const peek = () => toks[p] && toks[p].k;
    const take = k => { if (peek() !== k) throw new CalcError('expected ' + k); return toks[p++]; };
    function expr() {
      let v = term();
      while (peek() === '+' || peek() === '-') { const op = toks[p++].k; const r = term(); v = op === '+' ? v + r : v - r; }
      return v;
    }
    function term() {
      let v = unary();
      while (peek() === '*' || peek() === '/') {
        const op = toks[p++].k; const r = unary();
        if (op === '/' && r === 0) throw new CalcError('division by zero');
        v = op === '*' ? v * r : v / r;
      }
      return v;
    }
    function unary() {
      if (peek() === '-') { p++; return -unary(); }
      if (peek() === '+') { p++; return unary(); }
      return power();
    }
    function power() {
      const base = postfix();
      if (peek() === '^') { p++; return Math.pow(base, unary()); }
      return base;
    }
    function postfix() {
      let v = primary();
      while (peek() === '!') { p++; v = factorial(v); }
      return v;
    }
    function primary() {
      const k = peek();
      if (k === 'num') return toks[p++].v;
      if (k === '(') { p++; const v = expr(); take(')'); return v; }
      if (k === 'fn') { const f = toks[p++].v; take('('); const v = expr(); take(')'); return apply(f, v); }
      throw new CalcError(k ? 'unexpected ' + k : 'incomplete expression');
    }
    const v = expr();
    if (p !== toks.length) throw new CalcError('unexpected ' + peek());
    return v;
  }

  function factorial(n) {
    if (n < 0 || !Number.isInteger(n) || n > 170) throw new CalcError('factorial needs a whole number 0-170');
    let r = 1; for (let i = 2; i <= n; i++) r *= i; return r;
  }

  function apply(f, x) {
    const rad = degrees ? x * Math.PI / 180 : x;
    switch (f) {
      case 'sin': return Math.sin(rad);
      case 'cos': return Math.cos(rad);
      case 'tan': {
        if (Math.abs(Math.cos(rad)) < 1e-12) throw new CalcError('tan undefined');
        return Math.tan(rad);
      }
      case 'log': if (x <= 0) throw new CalcError('log of non-positive'); return Math.log10(x);
      case 'ln': if (x <= 0) throw new CalcError('ln of non-positive'); return Math.log(x);
      case 'sqrt': if (x < 0) throw new CalcError('square root of negative'); return Math.sqrt(x);
    }
    throw new CalcError('unknown function');
  }

  function evaluate() {
    if (!entries.length) return;
    try {
      let v = parse(lex());
      if (!Number.isFinite(v)) throw new CalcError('result is not finite');
      v = parseFloat(v.toPrecision(15));
      if (Object.is(v, -0)) v = 0;
      entries = [{ t: 'num', v: String(v) }];
      justEvaluated = true;
      render();
    } catch (err) {
      errored = true;
      entries = [];
      render('Error: ' + (err instanceof CalcError ? err.message : 'invalid input'));
    }
  }

  function press(key) {
    if (key === 'clear') { entries = []; errored = justEvaluated = false; return render(); }
    if (key === 'mode') { degrees = !degrees; modeEl.textContent = degrees ? 'DEG' : 'RAD'; return; }
    if (errored) { errored = false; entries = []; justEvaluated = false; }
    if (key === '=') return evaluate();
    if (key === 'back') { entries.pop(); justEvaluated = false; return render(); }
    const continues = ['+', '-', '*', '/', 'pow', 'fact'].includes(key);
    if (justEvaluated && !continues) entries = [];
    justEvaluated = false;
    if (/^[0-9.]$/.test(key)) entries.push({ t: 'd', v: key });
    else if (['+', '-', '*', '/'].includes(key)) entries.push({ t: 'op', v: key });
    else if (key === 'pow') entries.push({ t: 'pow' });
    else if (key === 'fact') entries.push({ t: 'fact' });
    else if (key === '(') entries.push({ t: 'lp' });
    else if (key === ')') entries.push({ t: 'rp' });
    else if (key === 'pi' || key === 'e') entries.push({ t: 'const', v: key });
    else if (FNS.includes(key)) entries.push({ t: 'fn', v: key });
    render();
  }

  document.querySelectorAll('[data-key]').forEach(b => b.addEventListener('click', () => press(b.dataset.key)));

  const KEYMAP = { Enter: '=', '=': '=', Backspace: 'back', Escape: 'clear', '^': 'pow', '!': 'fact' };
  document.addEventListener('keydown', ev => {
    let key = KEYMAP[ev.key] || ev.key;
    if (/^[0-9.+\-*/()]$/.test(key) || Object.values(KEYMAP).includes(key)) {
      ev.preventDefault();
      press(key);
    }
  });
  render();
})();
