/* Static demo content. Everything mutable lives in state.js. */

const PALETTES = [
  ['#ff8a3d', '#c2185b', '#2a1033'],
  ['#ffd166', '#ef476f', '#2b0f22'],
  ['#7c5cff', '#22d3ee', '#0d1030'],
  ['#3ddc97', '#1e6bff', '#071a24'],
  ['#c6ff6b', '#00a389', '#0a1f16'],
  ['#ff9f68', '#6a4cff', '#160f2e'],
];

const VOICES = [
  { id: 'maya', name: 'Maya', desc: 'Warm, measured storyteller', color: '#ff6a5a' },
  { id: 'daniel', name: 'Daniel', desc: 'Curious, quick, asks good questions', color: '#7c5cff' },
  { id: 'eleanor', name: 'Eleanor', desc: 'Calm and low, documentary tone', color: '#22b8cf' },
  { id: 'sam', name: 'Sam', desc: 'Bright and energetic', color: '#f59f00' },
  { id: 'priya', name: 'Priya', desc: 'Clear and precise, explainer', color: '#3ddc97' },
  { id: 'leo', name: 'Leo', desc: 'Deep and relaxed, late-night radio', color: '#e64980' },
];

const LANGUAGES = ['English', 'Russian', 'German', 'Spanish'];
const STYLES = {
  Documentary: 'Scenes and narration, few jokes, strong sense of place',
  Explainer: 'One idea at a time, analogies, recaps before reveals',
  Conversational: 'Loose, personal, hosts react to each other',
};

const STAGES = [
  { name: 'Research', active: 'Researching', done: '38 sources · 112 notes' },
  { name: 'Plan', active: 'Planning the story', done: '7 acts' },
  { name: 'Script', active: 'Writing the script', done: 'Draft 2' },
  { name: 'Fact-check', active: 'Checking facts', done: '64 claims' },
  { name: 'Recording', active: 'Recording', done: '214 lines' },
  { name: 'Listening check', active: 'Listening back', done: 'Matches script' },
];

const NOW = [
  { title: 'Reading sources', text: 'Searching museum records and scholarly histories. Your materials are read first.', stats: [[14, 'sources read'], [41, 'notes'], [6, 'open questions']] },
  { title: 'Planning the story', text: 'Choosing the central question and the order of reveals. A separate editor reviews the plan before writing starts.', stats: [[5, 'acts drafted'], ['6/6', 'questions answered']] },
  { title: 'Writing the script', text: 'Writing act 4 of 7. The writer tracks what the listener already knows, so nothing is explained twice.', stats: [['3/7', 'acts written'], ['~13 min', 'so far']] },
  { title: 'Checking every claim against its source', text: 'Each factual claim in the script is matched to the exact passage that supports it.', stats: [[51, 'confirmed'], [9, 'checking'], [1, 'sent back to research']], bar: [51, 9, 1, 64] },
  { title: 'Recording', text: 'Recording line by line. Names follow the show’s pronunciation list.', stats: [['128/214', 'lines recorded']] },
  { title: 'Listening back', text: 'Listening to the whole recording and re-recording any line where words were lost or added.', stats: [[3, 'lines re-recorded'], ['1/2', 'round']] },
];

const FEED = [
  ['14:02', 'Fact-check', '51 of 64 claims confirmed'],
  ['14:01', 'Fact-check', 'Asked research: when exactly was the letter read to the Académie?'],
  ['13:58', 'Research', 'Found the British Museum record for the stone (EA24)'],
  ['13:44', 'Script', 'Draft 2 finished · ~29 min read-through'],
  ['13:20', 'Editor', 'Tighten act 3, drop a repeated reveal about cartouches'],
  ['12:51', 'Script', 'Draft 1 finished · ~33 min read-through'],
  ['12:07', 'Plan', 'Story plan approved: 7 acts'],
];

const CHAPTERS = [
  { t: 0, title: 'A stone nobody could read' },
  { t: 220, title: 'Three scripts, one decree' },
  { t: 495, title: "Young's half-solution" },
  { t: 782, title: "Champollion's Coptic bet" },
  { t: 1110, title: '27 September 1822' },
  { t: 1390, title: 'What was actually solved' },
  { t: 1625, title: 'Why it still matters' },
];
const DURATION = 1788;

const PLANS = {
  default: {
    question: 'The Rosetta Stone came with a translation. Why did it still take 23 years to read hieroglyphs?',
    ending: 'The script was mixed: sounds and meanings side by side. Reading it needed someone who could hear the language behind it.',
    acts: [
      ['A stone nobody could read', 'Open on the slab in a wall at Rashid, 1799, and the 23-year silence that followed.', 4],
      ['Three scripts, one decree', 'Why having the Greek translation was not enough.', 4],
      ["Young's half-solution", 'Royal names in cartouches and the phonetic idea, and the belief that stopped him.', 5],
      ["Champollion's Coptic bet", 'Hearing the Egyptian language behind the signs.', 5],
      ['27 September 1822', 'The letter to Dacier, and what the famous fainting story really is.', 4],
      ['What was actually solved', 'A system, not a dictionary: decades of work still ahead.', 4],
      ['Why it still matters', 'Mixed scripts and the lesson Young missed.', 3],
    ],
  },
  enigma: {
    question: 'Enigma had 158 quintillion settings. How did people break it every single day?',
    ending: 'Enigma fell to operator habits and Polish mathematics more than to brute force, and the secret held for 30 years.',
    acts: [
      ['A machine built to be unbreakable', 'Open on a German operator setting the rotors on a winter morning in 1940.', 4],
      ['The Polish head start', 'Rejewski reconstructs the wiring with permutation theory in 1932.', 6],
      ['Handing it over', 'July 1939: the Poles share everything with Britain and France, weeks before the invasion.', 4],
      ['Cribs and the bombe', 'Turing and Welchman turn predictable messages into a machine search.', 6],
      ['The naval problem', 'Why U-boat Enigma stayed dark for months, and what the captured codebooks changed.', 5],
      ['Keeping the secret', 'How Ultra was used without revealing it, and why the story stayed hidden until 1974.', 5],
    ],
  },
};

const TRANSCRIPT = [
  { t: 0, who: 'Maya', text: 'In July 1799, French soldiers rebuilding a fort near the town of Rashid pulled a broken slab of dark stone out of an old wall.', refs: [5] },
  { t: 14, who: 'Daniel', text: 'And for the next twenty-three years, nobody on Earth could read the most famous part of it.' },
  { t: 24, who: 'Maya', text: "That's the question for today: the answer was literally carved next to a translation. So why did it take so long?" },
  { t: 220, who: 'Daniel', text: 'The stone carries one decree in three scripts: hieroglyphic, demotic, and ancient Greek.', refs: [1] },
  { t: 236, who: 'Maya', text: 'Greek was the easy part. Scholars could read it within weeks. The trap was assuming the other two simply said the same thing word for word.' },
  { t: 495, who: 'Daniel', text: 'Thomas Young was a physician, a physicist, and frankly a bit of a show-off.' },
  { t: 503, who: 'Maya', text: 'He worked out that the oval rings, the cartouches, held royal names, and that some signs stood for sounds.', refs: [3, 4] },
  { t: 532, who: 'Daniel', text: 'Young published his findings anonymously in the 1819 supplement to the Encyclopaedia Britannica.', refs: [3] },
  { t: 782, who: 'Maya', text: 'Champollion had a different weapon: he spoke Coptic, the last stage of the Egyptian language.', refs: [4] },
  { t: 805, who: 'Daniel', text: 'So when he saw a sign that looked like a sun, he could ask: what is "sun" in Coptic? Ra.' },
  { t: 1110, who: 'Maya', text: 'On 27 September 1822 he read his letter to Monsieur Dacier at the Académie in Paris.', refs: [2] },
  { t: 1128, who: 'Daniel', text: 'There\'s a famous story that he ran to his brother, shouted "Je tiens l\'affaire!", and fainted. Worth saying: that comes from a family account written later.', refs: [4] },
  { t: 1390, who: 'Maya', text: 'What he solved in 1822 was a system, not a dictionary. Reading full texts took decades more.', refs: [1, 4] },
  { t: 1625, who: 'Daniel', text: 'And the real lesson is the one Young missed: the script was mixed. Sounds and meanings, side by side.' },
  { t: 1660, who: 'Maya', text: 'Which is why a stone with a translation still needed someone who could hear the language behind it.' },
];

const SOURCES = [
  { n: 1, title: 'Cracking Codes: The Rosetta Stone and Decipherment', by: 'R. B. Parkinson · British Museum Press, 1999', kind: 'Scholarly book', claims: ['One decree in three scripts', 'Greek read within weeks', 'A system, not a dictionary'], read: 'partial', pages: '1–120 of 210' },
  { n: 2, title: "Lettre à M. Dacier relative à l'alphabet des hiéroglyphes phonétiques", by: 'J.-F. Champollion · Paris, 1822', kind: 'Primary source', claims: ['Letter read on 27 September 1822', 'Phonetic signs used for native names too'], read: 'full' },
  { n: 3, title: '"Egypt", Supplement to the Encyclopaedia Britannica, vol. 4', by: 'T. Young · 1819', kind: 'Primary source', claims: ['Cartouches hold royal names', 'Published anonymously'], read: 'full' },
  { n: 4, title: 'Cracking the Egyptian Code: The Revolutionary Life of Jean-François Champollion', by: 'A. Robinson · Oxford University Press, 2012', kind: 'Your material', claims: ['Champollion spoke Coptic', 'The fainting story is a family account', 'Reading full texts took decades'], read: 'full', mine: true },
  { n: 5, title: 'Rosetta Stone (EA24), collection record', by: 'The British Museum', kind: 'Museum record', claims: ['Found in July 1799 near Rashid'], read: 'full' },
];

/* Spots the listening check could not settle on its own. Name spellings it is
   confident about are not shown as decisions, only counted. */
const SPOTS = [
  { id: 'f1', t: 532, who: 'Daniel', line: 7, script: 'Young published his findings anonymously in the <mark>1819</mark> supplement to the Encyclopaedia Britannica.', heard: 'Young published his findings anonymously in the <del>1819</del> supplement to the Encyclopaedia Britannica.', why: 'The year “1819” seems to be missing.' },
  { id: 'f2', t: 787, who: 'Maya', line: 8, script: 'Champollion had a different weapon: he spoke Coptic, the last stage of the <mark>Egyptian</mark> language.', heard: 'he spoke Coptic, the last stage of the Egyptian, <ins>the Egyptian</ins> language.', why: '“the Egyptian” seems to be said twice.' },
  { id: 'f3', t: 1402, who: 'Maya', line: 12, script: 'Reading full texts <mark>took</mark> decades more.', heard: 'Reading full texts <ins>actually</ins> took decades more.', why: 'An extra word, “actually”, seems to have slipped in.' },
];
const SKIPPED_NAMES = ['Åkerblad', 'Dacier', 'Ramesses', 'demotic'];

const FIX_TYPES = {
  pron: { icon: '🗣', title: 'Mispronounced word', sub: 'A name or word sounds wrong', text: false },
  delivery: { icon: '🎚', title: 'Delivery sounds off', sub: 'Pace, tone, emphasis or a pause', text: false },
  wording: { icon: '✎', title: 'Change the wording', sub: 'Say it differently', text: true },
  fact: { icon: '⚑', title: 'Something is wrong', sub: 'A fact, date or name is incorrect', text: true },
};

const SEED = {
  shows: [
    {
      id: 'decoded', name: 'Decoded', desc: 'How people cracked the hardest puzzles in history.', lang: 'English', color: 0, glyph: '𓂀',
      audience: 'Curious adults who like history and science', knows: 'School-level history. No linguistics or cryptography.',
      format: 'Conversation', hosts: [
        { voice: 'maya', name: 'Maya', role: 'Warm and precise. Loves a telling detail.' },
        { voice: 'daniel', name: 'Daniel', role: 'Friendly skeptic. Quick with a joke, hates hand-waving.' },
      ],
      relation: 'Old friends. Whoever did the reading tells the story; the other hears it fresh and pushes back.', teller: 'maya',
      style: 'Explainer', dos: 'Concrete scenes, one idea at a time, recap before a big reveal', avoid: 'Cliffhanger teasers, “buckle up”, fake banter',
      minutes: 30, strict: false, approve: { plan: false, script: true },
      rules: { contested: 'both', quotes: 'exact', uncertainty: 'air' },
      prons: [['Champollion', 'shahm-pol-YON'], ['Åkerblad', 'OH-ker-blahd']],
      exportFmt: 'MP3',
    },
    {
      id: 'ports', name: 'Port Cities', desc: 'Documentary stories about the places where trade meets the sea.', lang: 'English', color: 3, glyph: '⚓',
      audience: 'People who enjoy narrative history', knows: 'General knowledge. No economics background.',
      format: 'Solo', hosts: [{ voice: 'eleanor', name: 'Eleanor', role: 'Narrator. Calm, observant, lets scenes breathe.' }],
      relation: '', style: 'Documentary', dos: 'Open on a place and a person, use primary sources', avoid: 'Lists of statistics, modern slang',
      minutes: 45, strict: true, approve: { plan: false, script: false },
      rules: { contested: 'both', quotes: 'exact', uncertainty: 'air' },
      prons: [['Felixstowe', 'FEE-lix-stow']],
      exportFmt: 'MP3',
    },
  ],
  episodes: [
    { id: 'hieroglyphs', show: 'decoded', title: 'How the Egyptian hieroglyphs were deciphered', question: 'How did scholars actually crack hieroglyphs, and why did it take 23 years after the Rosetta Stone was found?', glyph: '𓂀', minutes: 30, stage: 'review', progress: 5, planReview: false, version: 1, spent: 5.42, est: '$4–7', updated: '12 min ago', materials: [{ name: 'Robinson — Cracking the Egyptian Code.pdf', must: true }] },
    { id: 'enigma', show: 'decoded', title: 'How Enigma was broken', question: 'Enigma had 158 quintillion settings. How did people break it every single day?', glyph: 'E', minutes: 30, stage: 'plan', progress: 1, planReview: true, version: 0, spent: 1.10, est: '$4–7', updated: '1 h ago', materials: [] },
    { id: 'phaistos', show: 'decoded', title: 'The Phaistos Disc', question: 'Is the Phaistos Disc a real script, a game, or a forgery, and how would we ever know?', glyph: '◉', minutes: 30, stage: 'script', progress: 3, planReview: false, scriptReview: true, version: 0, spent: 3.40, est: '$4–7', updated: '25 min ago', materials: [] },
    { id: 'linearb', show: 'decoded', title: 'Linear B: the script that turned out to be Greek', question: 'Why did everyone assume Linear B was not Greek, and how did an architect prove them wrong?', glyph: 'Λ', minutes: 30, stage: 'production', progress: 3, planReview: false, version: 0, spent: 3.05, teller: 'daniel', est: '$4–7', updated: 'now', materials: [], auto: true },
    { id: 'gps', show: 'decoded', title: 'Why GPS needs relativity', question: 'Why would GPS drift by kilometres a day without Einstein?', glyph: '◎', minutes: 15, stage: 'accepted', progress: 5, planReview: false, version: 2, spent: 2.31, teller: 'daniel', est: '$2–4', updated: 'Nov 14', accepted: { version: 2, at: 'Nov 14' }, materials: [] },
    { id: 'voynich', show: 'decoded', title: 'The Voynich manuscript', question: 'What do we actually know about the Voynich manuscript, and what is pure speculation?', glyph: 'V', minutes: 30, stage: 'stopped', progress: 1, planReview: false, version: 0, spent: 0.84, est: '$4–7', updated: 'Nov 20', materials: [] },
    { id: 'containers', show: 'ports', title: 'How the shipping container emptied the docks', question: 'What happened to port cities when the box arrived?', glyph: '▦', minutes: 45, stage: 'attention', progress: 2, planReview: false, version: 0, spent: 2.60, est: '$6–10', updated: 'Nov 21', materials: [] },
    { id: 'hansa', show: 'ports', title: "The Hanseatic League's last stand", question: 'Why did the most powerful trade network in northern Europe fade away?', glyph: 'H', minutes: 45, stage: 'accepted', progress: 5, planReview: false, version: 1, spent: 7.12, est: '$6–10', updated: 'Nov 3', accepted: { version: 1, at: 'Nov 3' }, materials: [] },
    { id: 'venice', show: 'ports', title: 'Venice and the first quarantine', question: 'How did Venice invent quarantine, and did it work?', glyph: 'Q', minutes: 45, stage: 'accepted', progress: 5, planReview: false, version: 1, spent: 6.48, est: '$6–10', updated: 'Oct 12', accepted: { version: 1, at: 'Oct 12' }, archived: true, materials: [] },
  ],
  account: {
    name: 'Yaroslav Abramov', email: 'yaroslav@example.com', uiLang: 'English',
    notify: { needs: true, ready: true, weekly: false },
    balance: 31.60, monthLimit: 50, askOver: true, retention: '1 year',
    payments: [['Nov 1', 'Top-up', 50.00], ['Oct 2', 'Top-up', 25.00], ['Sep 5', 'Top-up', 25.00]],
  },
};
