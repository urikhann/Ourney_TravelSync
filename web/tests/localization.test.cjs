const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const assert = require('node:assert/strict');
const { createElement } = require('react');
const { renderToStaticMarkup } = require('react-dom/server');
const ts = require('typescript');
const root = path.join(__dirname, '../src');
const compile = file => ts.transpileModule(fs.readFileSync(path.join(root, file), 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2020 },
}).outputText;
const dictionary = {};
new Function('exports', compile('i18n.ko.ts'))(dictionary);
const { KO } = dictionary;
const poiText = {};
new Function('exports', compile('poiText.ts'))(poiText);
const parse = file => ts.createSourceFile(file, fs.readFileSync(file, 'utf8'), ts.ScriptTarget.Latest, true);
const walk = (node, visit) => { visit(node); ts.forEachChild(node, child => walk(child, visit)); };
const files = dir => fs.readdirSync(dir, { withFileTypes: true }).flatMap(e => e.isDirectory()
  ? files(path.join(dir, e.name)) : /\.tsx?$/.test(e.name) ? [path.join(dir, e.name)] : []);
function literalOptions(node) {
  if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) return [node.text];
  if (ts.isConditionalExpression(node)) return [...literalOptions(node.whenTrue), ...literalOptions(node.whenFalse)];
  if (ts.isBinaryExpression(node) && [ts.SyntaxKind.BarBarToken, ts.SyntaxKind.QuestionQuestionToken].includes(node.operatorToken.kind))
    return [...literalOptions(node.left), ...literalOptions(node.right)];
  return [];
}
function i18n(language) {
  const result = {};
  const requireStub = name => {
    if (name === './i18n.ko') return dictionary;
    if (name.endsWith('.svg')) {
      assert.ok(fs.existsSync(path.join(root, name)), `Missing asset: ${name}`);
      return { default: name };
    }
    return require(name);
  };
  new Function('require', 'exports', 'localStorage', 'navigator', compile('i18n.tsx'))(
    requireStub, result, { getItem: () => language }, { language });
  return result;
}

test('every fixed UI translation and error message has a Korean entry', () => {
  const missing = [];
  const check = (text, file) => {
    if (/[A-Za-z]/.test(text) && !Object.hasOwn(KO, text)) missing.push(`${path.relative(root, file)}: ${text}`);
  };
  for (const file of files(root).filter(f => !f.endsWith('i18n.ko.ts'))) {
    walk(parse(file), node => {
      if (ts.isCallExpression(node) && ts.isIdentifier(node.expression) && ['t', 'tr'].includes(node.expression.text) && node.arguments.length)
        literalOptions(node.arguments[0]).forEach(text => check(text, file));
      if (ts.isVariableDeclaration(node) && ['MESSAGES', 'SOURCE', 'CLOSED', 'scopeLabels'].includes(node.name.getText())
          && node.initializer && ts.isObjectLiteralExpression(node.initializer)) {
        for (const property of node.initializer.properties)
          if (ts.isPropertyAssignment(property) && ts.isStringLiteral(property.initializer)) check(property.initializer.text, file);
      }
      if (ts.isVariableDeclaration(node) && node.name.getText() === 'QUICK' && node.initializer)
        walk(node.initializer, item => {
          if (ts.isPropertyAssignment(item) && ['label', 'text'].includes(item.name.getText()) && ts.isStringLiteral(item.initializer))
            check(item.initializer.text, file);
        });
    });
  }
  assert.deepEqual(missing, []);
});

test('Korean translations preserve placeholders and have no duplicate keys', () => {
  const placeholders = text => [...new Set(text.match(/\{\w+\}/g) || [])].sort();
  const keys = new Set();
  walk(parse(path.join(root, 'i18n.ko.ts')), node => {
    if (!ts.isPropertyAssignment(node) || !ts.isStringLiteral(node.name) || !ts.isStringLiteral(node.initializer)) return;
    assert.ok(!keys.has(node.name.text), `Duplicate translation: ${node.name.text}`);
    keys.add(node.name.text);
    assert.deepEqual(placeholders(node.initializer.text), placeholders(node.name.text), node.name.text);
    assert.ok(node.initializer.text.trim(), `Empty translation: ${node.name.text}`);
  });
});

test('POI copy marks untranslated text with its source language', () => {
  function render(language, copy) {
    const components = {};
    const requireStub = name => ({ '../i18n': i18n(language), '../poiText': poiText })[name] ?? require(name);
    new Function('require', 'exports', compile('components/PlaceAbout.tsx'))(requireStub, components);
    return renderToStaticMarkup(createElement(components.PoiCopyText, { copy }));
  }
  const korean = { source: '해변을 따라 걷기', source_lang: 'ko' };
  assert.match(render('en', korean), /lang="ko">해변을 따라 걷기<\/span>.*Korean source/);
  assert.match(render('en', { ...korean, en: 'Walk along the beach' }), /lang="en">Walk along the beach<\/span>/);
  assert.match(render('ko', { source: 'Beach walk', source_lang: 'en' }), /lang="en">Beach walk<\/span>.*영어 원문/);
});

test('place details group unique source links and omit the existing map link', () => {
  const components = {};
  const requireStub = name => ({ '../i18n': i18n('en'), '../poiText': poiText })[name] ?? require(name);
  new Function('require', 'exports', compile('components/PlaceAbout.tsx'))(requireStub, components);
  const mapUrl = 'https://place.map.kakao.com/123';
  const menuUrl = 'https://cafe.example/menu';
  const meta = {
    description_summary: 'A café.', description_source_type: 'KAKAO_MAP', description_source_url: mapUrl,
    food_type: 'Café', food_type_source_url: menuUrl, menu_raw: 'Brewed coffee', menu_source_url: menuUrl,
  };
  const markup = renderToStaticMarkup(createElement(components.default, { meta, mapUrl }));
  assert.match(markup, /Source: Kakao Map/);
  assert.match(markup, /Reported menu/);
  assert.match(markup, /<summary>Sources<\/summary>/);
  assert.equal(markup.split(`href="${menuUrl}"`).length - 1, 1);
  assert.ok(!markup.includes(mapUrl));
  assert.ok(!markup.includes('Open source'));
  const mapOnly = renderToStaticMarkup(createElement(components.default, {
    meta: { ...meta, food_type_source_url: mapUrl, menu_source_url: mapUrl }, mapUrl,
  }));
  assert.ok(!mapOnly.includes('<summary>Sources</summary>'));
});

test('shared POI display fields support both languages on the same saved object', () => {
  const place = { id: 'beach-1', name: '해운대해수욕장', category: '해수욕장',
    visitor_copy: { fields: {
      name: { source: '해운대해수욕장', source_lang: 'ko', en: 'Haeundae Beach' },
      category: { source: '해수욕장', source_lang: 'ko', en: 'Beach' },
    } } };
  const saved = JSON.stringify(place);
  assert.equal(poiText.placeLabel(place, 'name', 'en'), 'Haeundae Beach');
  assert.equal(poiText.placeLabel(place, 'name', 'ko'), '해운대해수욕장');
  assert.equal(poiText.placeLabel(place, 'category', 'en'), 'Beach');
  assert.equal(poiText.placeLabel(place, 'category', 'ko'), '해수욕장');
  assert.equal(poiText.placeLabel({ name: place.name }, 'name', 'en'), place.name);
  assert.equal(JSON.stringify(place), saved);
});

test('recent UI labels, errors and recommendation reasons render in Korean', () => {
  const { t } = i18n('ko');
  assert.equal(t('{n} stops', { n: 3 }), '방문지 3곳');
  assert.equal(t('Choose Plan {x}', { x: 'A' }), '일정 A 선택');
  for (const key of ['Choose a date', 'Suggested change',
    'The optimizer returned an invalid response. Your saved plan is kept.',
    'Feature preferences guide this ranking because semantic scoring was unavailable or neutral.'])
    assert.match(t(key), /[가-힣]/);
});

test('known system messages follow the selected language while source text is preserved', () => {
  const en = i18n('en'), ko = i18n('ko');
  const question = 'Which date should I change? Choose a day below.';
  assert.equal(en.systemText(ko.systemText(question)), question);
  assert.equal(ko.systemText(question), KO[question]);
  assert.equal(ko.systemText('A member wrote this custom sentence.'), 'A member wrote this custom sentence.');
  assert.equal(en.systemText('고유한 장소 설명'), '고유한 장소 설명');
});

test('language dropdown shows flags before each label and marks the current language', () => {
  const { LangProvider, LangSwitch } = i18n('ko');
  const markup = renderToStaticMarkup(createElement(LangProvider, null, createElement(LangSwitch)));
  assert.match(markup, /<summary[^>]*aria-label="언어 · 한국어"[^>]*><img src="[^"]*flag-kr\.svg"[^>]*\/><span lang="ko">한국어<\/span>/);
  assert.match(markup, /<button[^>]*aria-pressed="false" lang="en"[^>]*><img src="[^"]*flag-us\.svg"[^>]*\/><span>English<\/span>/);
  assert.match(markup, /<button[^>]*aria-pressed="true" lang="ko"[^>]*><img src="[^"]*flag-kr\.svg"[^>]*\/><span>한국어<\/span>/);
});
