from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Set, Tuple


_PUNCT_RE = re.compile(r"[^\w\sа-яa-z0-9-]", flags=re.IGNORECASE)
_SPACE_RE = re.compile(r"\s+")
_WORD_CHAR_CLASS = r"а-яa-z0-9"

# Safe Russian case endings appended to stems of length >= 4
_RU_ENDINGS = (
    r"(?:а|я|у|ю|е|и|ы|о|ой|ей|ом|ем|ов|ев|ам|ям|ами|ями|ах|ях)?"
)

_RU_VOWELS = set("аеиоуыэюя")

_ROLE_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    (
        "carry",
        re.compile(
            r"(?<![" + _WORD_CHAR_CLASS + r"])(?:керри|кэрри|кэри|кери|carry|поз\s*1|1\s*поз|на\s*1(?:-?й|-?ой)?|первая\s+позиция|единичка)(?![" + _WORD_CHAR_CLASS + r"])"
        ),
    ),
    (
        "mid",
        re.compile(
            r"(?<![" + _WORD_CHAR_CLASS + r"])(?:мид|мидер|миду|миде|mid|midlane|поз\s*2|2\s*поз|на\s*2(?:-?й|-?ой)?|вторая\s+позиция|двойка)(?![" + _WORD_CHAR_CLASS + r"])"
        ),
    ),
    (
        "offlane",
        re.compile(
            r"(?<![" + _WORD_CHAR_CLASS + r"])(?:оффлейн|офлейн|оффлейнер|тройка|тройке|тройку|хард|хардер|хардлейн|offlane|поз\s*3|3\s*поз|на\s*3(?:-?й|-?ей)?|третья\s+позиция)(?![" + _WORD_CHAR_CLASS + r"])"
        ),
    ),
    (
        "soft_support",
        re.compile(
            r"(?<![" + _WORD_CHAR_CLASS + r"])(?:четверка|четверке|четверку|роум|роумер|семисап|софт\s*сап|soft\s*support|поз\s*4|4\s*поз|на\s*4(?:-?й|-?ой)?|четвертая\s+позиция)(?![" + _WORD_CHAR_CLASS + r"])"
        ),
    ),
    (
        "hard_support",
        re.compile(
            r"(?<![" + _WORD_CHAR_CLASS + r"])(?:пятерка|пятерке|пятерку|фуллсап|фулсап|фул\s*сап|хард\s*сап|hard\s*support|поз\s*5|5\s*поз|на\s*5(?:-?й|-?ой)?|пятая\s+позиция|саппорт|саппорте|саппорту|сап|сапе)(?![" + _WORD_CHAR_CLASS + r"])"
        ),
    ),
]

_MINUTE_PATTERNS: List[re.Pattern[str]] = [
    re.compile(r"\b(\d{1,3})\s*:\s*\d{2}\b"),
    re.compile(r"\b(\d{1,3})\s*(?:-?[яейюой]{1,2}\s*)?(?:мин(?:ут[аеуы]?)?)\b"),
    re.compile(r"\bна\s+(\d{1,3})(?:-?[йяейюой]{1,2})\b"),
    re.compile(r"\bминут[аеуы]?\s+(\d{1,3})\b"),
]

_RESET_PATTERN = re.compile(
    r"(?<![" + _WORD_CHAR_CLASS + r"])(?:новая\s+игра|новый\s+матч|следующая\s+катка|новая\s+катка|сбросить\s+матч|сброс\s+матча|начнем\s+заново)(?![" + _WORD_CHAR_CLASS + r"])"
)

_INTENT_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("pick", re.compile(r"(?:кого\s+пик|что\s+пик|кого\s+взять|кем\s+играть|пикнуть|контрпик|контр-пик|драфт)")),
    ("skills", re.compile(r"(?:что\s+качать|как\s+качать|скиллбилд|скилбилд|прокачк|максить|талант)")),
    ("buttons", re.compile(r"(?:как\s+жать|какие\s+кнопки|порядок\s+кнопок|комбо|прокаст|как\s+драться|как\s+играть\s+в\s+драке)")),
    ("items", re.compile(r"(?:что\s+купить|что\s+собрать|что\s+взять\s+из|какой\s+слот|сборк[ауеи]|айтембилд|билд|предмет|контрить\s+предмет|чем\s+контрить)")),
    ("glossary", re.compile(r"(?:что\s+такое|что\s+значит|объясни\s+термин|термин\s+)")),
]


def normalize_text(text: str) -> str:
    """Normalize Russian/English text: lowercase, ё->е, clean punctuation."""
    if not text:
        return ""
    s = text.lower().replace("ё", "е")
    # Replace apostrophes and slashes cleanly
    s = s.replace("'", "").replace("’", "").replace("`", "")
    s = s.replace("/", " ").replace("\\", " ")
    s = _PUNCT_RE.sub(" ", s)
    s = _SPACE_RE.sub(" ", s).strip()
    return s


def _build_alias_regex(alias_norm: str) -> re.Pattern[str]:
    """Build a word-boundary regex for an alias.

    Rules:
    - Short aliases (1-3 chars) match STRICTLY on word boundaries (no inflection).
    - Multi-word aliases match strictly on word boundaries (optional hyphen/space).
    - Single-word Russian aliases >= 4 chars support safe case endings on their stem.
    - English aliases >= 4 chars match on word boundaries (with optional plural 's').
    """
    escaped = re.escape(alias_norm).replace(r"\ ", r"[\s-]+").replace(r"\-", r"[\s-]+")
    lb = r"(?<![" + _WORD_CHAR_CLASS + r"])"
    rb = r"(?![" + _WORD_CHAR_CLASS + r"])"

    if " " in alias_norm or "-" in alias_norm or len(alias_norm) <= 3:
        return re.compile(f"{lb}{escaped}{rb}")

    is_cyrillic = all(("а" <= ch <= "я") for ch in alias_norm)
    if is_cyrillic and len(alias_norm) >= 4:
        stem = alias_norm
        # Strip trailing Russian vowel (-а/-я for >=4 chars, any vowel for >=5 chars)
        if (stem[-1] in ("а", "я") and len(stem) >= 4) or (stem[-1] in _RU_VOWELS and len(stem) >= 5):
            stem = stem[:-1]
        return re.compile(f"{lb}{re.escape(stem)}{_RU_ENDINGS}{rb}")

    # English word >= 4 chars
    return re.compile(f"{lb}{escaped}s?{rb}")


@dataclass
class ParsedQuery:
    raw_text: str
    normalized_text: str
    my_hero: Optional[str] = None
    enemies: List[str] = field(default_factory=list)
    allies: List[str] = field(default_factory=list)
    mentioned_heroes: List[str] = field(default_factory=list)
    mentioned_items: List[str] = field(default_factory=list)
    mentioned_neutrals: List[str] = field(default_factory=list)
    enemy_items: Dict[str, List[str]] = field(default_factory=dict)
    my_items: List[str] = field(default_factory=list)
    role: Optional[str] = None
    game_minute: Optional[int] = None
    intent: str = "general"
    glossary_ids: List[str] = field(default_factory=list)
    is_reset: bool = False


class EntityMatcher:
    """Deterministic matcher for Dota 2 heroes, items, neutral items, glossary, role, minute and intent."""

    def __init__(
        self,
        heroes: Dict[str, dict],
        items: Dict[str, dict],
        neutral_items: Dict[str, dict],
        glossary: List[dict],
    ) -> None:
        self.heroes = heroes
        self.items = items
        self.neutral_items = neutral_items
        self.glossary = glossary

        self._hero_patterns: List[Tuple[str, str, re.Pattern[str]]] = []
        self._item_patterns: List[Tuple[str, str, re.Pattern[str]]] = []
        self._neutral_patterns: List[Tuple[str, str, re.Pattern[str]]] = []
        self._glossary_patterns: List[Tuple[str, str, re.Pattern[str]]] = []

        self._hero_exact_map: Dict[str, str] = {}
        self._item_exact_map: Dict[str, str] = {}
        self._neutral_exact_map: Dict[str, str] = {}
        self._glossary_exact_map: Dict[str, str] = {}

        self._build_indices()

    def _collect_entity_aliases(self, entity_id: str, card: dict) -> List[str]:
        candidates: List[str] = [entity_id.replace("_", " ")]
        for key in ("name_en", "name_ru", "term"):
            val = card.get(key)
            if isinstance(val, str) and val.strip():
                candidates.append(val)
        for alias in card.get("aliases", []) or []:
            if isinstance(alias, str) and alias.strip():
                candidates.append(alias)
        seen: Set[str] = set()
        out: List[str] = []
        for raw in candidates:
            norm = normalize_text(raw)
            if norm and norm not in seen:
                seen.add(norm)
                out.append(norm)
        return out

    def _build_indices(self) -> None:
        self._hero_patterns, self._hero_exact_map = self._index_dict(self.heroes)
        self._item_patterns, self._item_exact_map = self._index_dict(self.items)
        self._neutral_patterns, self._neutral_exact_map = self._index_dict(self.neutral_items)

        glossary_dict = {entry["id"]: entry for entry in self.glossary if entry.get("id")}
        self._glossary_patterns, self._glossary_exact_map = self._index_dict(glossary_dict)

    def _index_dict(
        self, mapping: Dict[str, dict]
    ) -> Tuple[List[Tuple[str, str, re.Pattern[str]]], Dict[str, str]]:
        entries: List[Tuple[str, str, re.Pattern[str]]] = []
        exact_map: Dict[str, str] = {}
        for entity_id, card in mapping.items():
            for alias_norm in self._collect_entity_aliases(entity_id, card):
                exact_map.setdefault(alias_norm, entity_id)
                entries.append((alias_norm, entity_id, _build_alias_regex(alias_norm)))
        # Match longer aliases first to avoid partial overlap
        entries.sort(key=lambda x: len(x[0]), reverse=True)
        return entries, exact_map

    @staticmethod
    def _find_matches_with_spans(
        text_norm: str, patterns: List[Tuple[str, str, re.Pattern[str]]]
    ) -> List[Tuple[int, int, str]]:
        if not text_norm:
            return []
        occupied: List[Tuple[int, int]] = []
        hits: List[Tuple[int, int, str]] = []
        for _, entity_id, pattern in patterns:
            for m in pattern.finditer(text_norm):
                start, end = m.span()
                if any(not (end <= s or start >= e) for s, e in occupied):
                    continue
                occupied.append((start, end))
                hits.append((start, end, entity_id))
        hits.sort(key=lambda x: x[0])
        return hits

    def find_heroes_in_text(self, text: str) -> List[str]:
        norm = normalize_text(text)
        hits = self._find_matches_with_spans(norm, self._hero_patterns)
        return self._dedupe_ids(h[2] for h in hits)

    def find_items_in_text(self, text: str) -> List[str]:
        norm = normalize_text(text)
        hits = self._find_matches_with_spans(norm, self._item_patterns)
        return self._dedupe_ids(h[2] for h in hits)

    def find_neutrals_in_text(self, text: str) -> List[str]:
        norm = normalize_text(text)
        hits = self._find_matches_with_spans(norm, self._neutral_patterns)
        return self._dedupe_ids(h[2] for h in hits)

    def find_glossary_in_text(self, text: str) -> List[str]:
        norm = normalize_text(text)
        hits = self._find_matches_with_spans(norm, self._glossary_patterns)
        return self._dedupe_ids(h[2] for h in hits)

    def match_single_hero(self, raw_name: str, allow_fuzzy: bool = True) -> Optional[str]:
        return self._match_single(
            raw_name,
            self._hero_exact_map,
            self._hero_patterns,
            allow_fuzzy=allow_fuzzy,
        )

    def match_single_item(self, raw_name: str, allow_fuzzy: bool = True) -> Optional[str]:
        return self._match_single(
            raw_name,
            self._item_exact_map,
            self._item_patterns,
            allow_fuzzy=allow_fuzzy,
        )

    def match_single_neutral(self, raw_name: str, allow_fuzzy: bool = True) -> Optional[str]:
        return self._match_single(
            raw_name,
            self._neutral_exact_map,
            self._neutral_patterns,
            allow_fuzzy=allow_fuzzy,
        )

    def match_single_glossary(self, raw_name: str, allow_fuzzy: bool = True) -> Optional[str]:
        return self._match_single(
            raw_name,
            self._glossary_exact_map,
            self._glossary_patterns,
            allow_fuzzy=allow_fuzzy,
        )

    def _match_single(
        self,
        raw_name: str,
        exact_map: Dict[str, str],
        patterns: List[Tuple[str, str, re.Pattern[str]]],
        allow_fuzzy: bool = True,
    ) -> Optional[str]:
        norm = normalize_text(raw_name)
        if not norm:
            return None
        if norm in exact_map:
            return exact_map[norm]
        hits = self._find_matches_with_spans(norm, patterns)
        if hits:
            return hits[0][2]
        if allow_fuzzy and len(norm) >= 4:
            # Restrict fuzzy matching to keys of similar length and same starting prefix
            candidates = [
                k for k in exact_map.keys()
                if len(k) >= 4 and k[:2] == norm[:2] and abs(len(k) - len(norm)) <= 3
            ]
            matches = difflib.get_close_matches(norm, candidates, n=1, cutoff=0.84)
            if matches:
                return exact_map[matches[0]]
        return None

    def extract_role(self, text: str) -> Optional[str]:
        norm = normalize_text(text)
        for role_id, pattern in _ROLE_PATTERNS:
            if pattern.search(norm):
                return role_id
        return None

    def extract_minute(self, text: str) -> Optional[int]:
        raw_low = (text or "").lower()
        colon_m = _MINUTE_PATTERNS[0].search(raw_low)
        if colon_m:
            try:
                val = int(colon_m.group(1))
                if 0 <= val <= 180:
                    return val
            except ValueError:
                pass
        norm = normalize_text(text)
        for pattern in _MINUTE_PATTERNS[1:]:
            m = pattern.search(norm)
            if m:
                try:
                    val = int(m.group(1))
                    if 0 <= val <= 180:
                        return val
                except ValueError:
                    continue
        return None

    def extract_intent(self, text: str) -> str:
        norm = normalize_text(text)
        for intent, pattern in _INTENT_PATTERNS:
            if pattern.search(norm):
                return intent
        return "general"

    def is_reset_phrase(self, text: str) -> bool:
        norm = normalize_text(text)
        return bool(_RESET_PATTERN.search(norm))

    def parse_query(self, text: str, forced_mode: Optional[str] = None) -> ParsedQuery:
        norm = normalize_text(text)
        pq = ParsedQuery(
            raw_text=text,
            normalized_text=norm,
            role=self.extract_role(norm),
            game_minute=self.extract_minute(text),
            intent=forced_mode or self.extract_intent(norm),
            is_reset=self.is_reset_phrase(norm),
        )

        hero_hits = self._find_matches_with_spans(norm, self._hero_patterns)
        item_hits = self._find_matches_with_spans(norm, self._item_patterns)
        neutral_hits = self._find_matches_with_spans(norm, self._neutral_patterns)
        glossary_hits = self._find_matches_with_spans(norm, self._glossary_patterns)

        pq.mentioned_heroes = self._dedupe_ids(h[2] for h in hero_hits)
        pq.mentioned_items = self._dedupe_ids(h[2] for h in item_hits)
        pq.mentioned_neutrals = self._dedupe_ids(h[2] for h in neutral_hits)
        pq.glossary_ids = self._dedupe_ids(h[2] for h in glossary_hits)

        self._assign_hero_sides(norm, hero_hits, item_hits, pq)
        return pq

    def _assign_hero_sides(
        self,
        norm: str,
        hero_hits: List[Tuple[int, int, str]],
        item_hits: List[Tuple[int, int, str]],
        pq: ParsedQuery,
    ) -> None:
        if not hero_hits:
            # If user mentions items without heroes, treat as my_items if "у меня" or "купил"
            if pq.mentioned_items and re.search(r"(?:у меня|купил|собрал|есть)", norm):
                pq.my_items = list(pq.mentioned_items)
            return

        # Find "против / vs / у врага" boundary
        vs_match = re.search(
            r"(?<![" + _WORD_CHAR_CLASS + r"])(?:против|vs|вс|у враг(?:а|ов)?|вражеск(?:ий|ие|ого|их))(?![" + _WORD_CHAR_CLASS + r"])",
            norm,
        )
        ally_match = re.search(
            r"(?<![" + _WORD_CHAR_CLASS + r"])(?:союзник(?:и|а|ов)?|со мной|в команде)(?![" + _WORD_CHAR_CLASS + r"])",
            norm,
        )

        if vs_match:
            vs_pos = vs_match.start()
            ally_pos = ally_match.start() if ally_match else None
            before_vs = [h for h in hero_hits if h[1] <= vs_pos]
            after_vs = [h for h in hero_hits if h[0] >= vs_pos]

            if before_vs:
                # First hero before "против" is typically my_hero (unless in pick mode with "союзники")
                if ally_pos is not None and ally_pos < before_vs[0][0]:
                    pq.allies = self._dedupe_ids(h[2] for h in before_vs)
                else:
                    pq.my_hero = before_vs[0][2]
                    if len(before_vs) > 1:
                        pq.allies = self._dedupe_ids(h[2] for h in before_vs[1:])

            pq.enemies = self._dedupe_ids(h[2] for h in after_vs if h[2] != pq.my_hero)

            # Associate items with the nearest preceding hero after "против" (e.g. "фантомки с бабочкой")
            for i_start, _, item_id in item_hits:
                if i_start >= vs_pos:
                    preceding_enemies = [h for h in after_vs if h[1] <= i_start]
                    if preceding_enemies:
                        owner = preceding_enemies[-1][2]
                        pq.enemy_items.setdefault(owner, [])
                        if item_id not in pq.enemy_items[owner]:
                            pq.enemy_items[owner].append(item_id)
                else:
                    if item_id not in pq.my_items:
                        pq.my_items.append(item_id)
            return

        # No explicit "против" keyword: decide based on intent and phrasing
        if pq.intent == "pick":
            # In pick mode, mentioned heroes are enemies to counter
            pq.enemies = list(pq.mentioned_heroes)
            return

        if pq.intent in ("skills", "buttons"):
            pq.my_hero = pq.mentioned_heroes[0]
            if len(pq.mentioned_heroes) > 1:
                pq.enemies = [h for h in pq.mentioned_heroes[1:] if h != pq.my_hero]
            return

        # Check explicit self indicators ("я на <hero>", "играю на <hero>", "за <hero>")
        first_start = hero_hits[0][0]
        prefix = norm[max(0, first_start - 18) : first_start]
        if re.search(r"(?:я\s+на|играю\s+на|играю\s+за|на|за|мой\s+герой|взял|пикнул)\s*$", prefix):
            pq.my_hero = hero_hits[0][2]
            if len(hero_hits) > 1:
                pq.enemies = self._dedupe_ids(h[2] for h in hero_hits[1:] if h[2] != pq.my_hero)
        else:
            # Default: single hero in items/general -> enemy if asking to counter, else my_hero
            if re.search(r"(?:контр|убить|пережить|закрыть|спастись)", norm):
                pq.enemies = list(pq.mentioned_heroes)
            elif len(pq.mentioned_heroes) == 1:
                pq.my_hero = pq.mentioned_heroes[0]
            else:
                pq.enemies = list(pq.mentioned_heroes)

    @staticmethod
    def _dedupe_ids(ids: Iterable[str]) -> List[str]:
        seen: Set[str] = set()
        out: List[str] = []
        for x in ids:
            if x and x not in seen:
                seen.add(x)
                out.append(x)
        return out
