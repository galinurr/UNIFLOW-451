"""US11 Automatically Route Request — chooses the department for a request.

    route(form, text, rules, default_department, student_dean=None, names=None) -> {
        "department": department code,
        "rule":       the rule that decided, or None (default office / several offices),
        "matched":    words of the request that matched the rule,
        "confidence": "high" | "medium" | "low",
        "reason":     short explanation shown to the student and the office,
    }

form          = {code, category, department}   (department may be None)
text          = comment + text of the completed form
rules         = [{id, name, priority, form_code, category, keywords, department, active}]
                department may be STUDENT_DEAN: the dean's office of the student's faculty
student_dean  = code of the dean's office of the student's faculty (dean_for_faculty), or None
names         = {code: office name} used in the reason; codes are shown without it

Rules are tried by priority (lower first, then id); a rule applies when its form
code and category (if set) are the request's.
* A rule without keywords decides at once: the form's own office ("high"
  confidence) or the office of the form's category ("medium").
* Rules with keywords read the text. A keyword matches a word of the text up to
  its ending ("общежитии" = "общежитие"); if no keyword matches directly, words
  of the same meaning count too (ai/thesaurus.py: "жатақхана", "hostel" ...).
  When the matching keyword rules point to two or more different offices, the
  request is about several things and goes to the default office (the Advising
  Desk) instead of guessing. Two different matched words give "medium"
  confidence, one word or a match by meaning only gives "low".
* No rule -> the default office, "low".
Pure function: no Flask, no database.
"""
from .search import STOPWORDS, normalize, words_match
from .thesaurus import concepts_of

STUDENT_DEAN = "STUDENT_DEAN"


def keyword_hits(text, keywords):
    """Keywords found in the text: one word up to its ending, a phrase as a whole."""
    words = normalize(text).split()
    hits = []
    for kw in keywords or []:
        parts = normalize(kw).split()
        if not parts:
            continue
        if len(parts) == 1:
            if any(words_match(parts[0], w) for w in words):
                hits.append(kw)
        else:
            n = len(parts)
            if any(all(words_match(p, w) for p, w in zip(parts, words[i:i + n]))
                   for i in range(len(words) - n + 1)):
                hits.append(kw)
    return hits



def _drop_covered(hits):
    """A keyword found only as part of a longer phrase of another rule does not count:
    in "grade appeal" the phrase (dean's office) wins over the word "grade" (registrar)."""
    phrases = [(rid, normalize(kw).split()) for rid, kws in hits.items() for kw in kws]
    phrases = [(rid, parts) for rid, parts in phrases if len(parts) > 1]

    def covered(rid, kw):
        parts = normalize(kw).split()
        return any(other != rid and len(longer) > len(parts) and any(
            all(words_match(p, w) for p, w in zip(parts, longer[i:i + len(parts)]))
            for i in range(len(longer) - len(parts) + 1))
            for other, longer in phrases)

    kept = {rid: [kw for kw in kws if not covered(rid, kw)] for rid, kws in hits.items()}
    return {rid: kws for rid, kws in kept.items() if kws}

def hit_words(text, keywords):
    """Words of the text matched by the keywords (a phrase counts with all its words)."""
    words = normalize(text).split()
    found = set()
    for kw in keywords or []:
        parts = normalize(kw).split()
        if len(parts) == 1:
            found.update(w for w in words if words_match(parts[0], w))
        elif parts:
            n = len(parts)
            for i in range(len(words) - n + 1):
                if all(words_match(p, w) for p, w in zip(parts, words[i:i + n])):
                    found.update(words[i:i + n])
    return found


def meaning_hits(text, keywords):
    """Words of the text that mean the same as one of the keywords (shared thesaurus
    concept), e.g. "hostel" for the keyword "общежитие". Returns those text words."""
    wanted = set()
    for kw in keywords or []:
        parts = normalize(kw).split()
        if len(parts) == 1:   # a phrase ("grade appeal") counts only as a whole, in keyword_hits
            wanted.update(concepts_of(parts[0]))
    if not wanted:
        return []
    found = []
    for word in dict.fromkeys(normalize(text).split()):
        if len(word) > 2 and word not in STOPWORDS and set(concepts_of(word)) & wanted:
            found.append(word)
    return found


def dean_for_faculty(faculty, deans):
    """The dean's office of a faculty. deans = {office code: faculty name}.
    The name is compared without case; a shortened name also works
    ("Business School" for "International Business School")."""
    wanted = normalize(faculty)
    if not wanted:
        return None
    for code, name in deans.items():
        name = normalize(name)
        if name and (name == wanted or (len(wanted) >= 8 and (wanted in name or name in wanted))):
            return code
    return None


def _conditions_hold(rule, form):
    if not rule.get("active", True):
        return False
    if rule.get("form_code") and rule["form_code"] != form["code"]:
        return False
    if rule.get("category") and rule["category"] != form.get("category"):
        return False
    return True


def _name(code, names):
    return (names or {}).get(code, code)


def route(form, text, rules, default_department, student_dean=None, names=None):
    ordered = sorted(rules, key=lambda r: (r.get("priority", 100), r.get("id") or 0))
    applicable = [r for r in ordered if _conditions_hold(r, form)]

    def target(rule):
        return student_dean if rule["department"] == STUDENT_DEAN else rule["department"]

    def no_faculty(rule, matched, how):
        return {"department": default_department, "rule": rule, "matched": matched, "confidence": "low",
                "reason": f"{how}, but the faculty is not filled in the profile: "
                          f"the {_name(default_department, names)} will send it to the right dean's office"}

    keyword_rules = [r for r in applicable if r.get("keywords")]
    direct = {id(r): keyword_hits(text, r["keywords"]) for r in keyword_rules}
    direct = _drop_covered({k: v for k, v in direct.items() if v})
    by_meaning = {}
    if not direct:
        by_meaning = {id(r): meaning_hits(text, r["keywords"]) for r in keyword_rules}
        by_meaning = {k: v for k, v in by_meaning.items() if v}
    hits = direct or by_meaning

    for rule in applicable:
        if rule.get("keywords"):
            if id(rule) not in hits:
                continue
            matching = [r for r in keyword_rules if id(r) in hits]
            offices = list(dict.fromkeys(target(r) or STUDENT_DEAN for r in matching))
            if len(offices) > 1:
                topics = ", ".join(_name(o, names) if o != STUDENT_DEAN else "the dean's office"
                                   for o in offices)
                words = list(dict.fromkeys(w for r in matching for w in hits[id(r)]))
                return {"department": default_department, "rule": None, "matched": words, "confidence": "low",
                        "reason": f"the request is about several offices ({topics}): "
                                  f"the {_name(default_department, names)} will send it to the right one"}
            matched = list(dict.fromkeys(w for r in matching for w in hits[id(r)]))
            shown = ", ".join(matched[:3])
            how = f"the request mentions: {shown}" if direct else f"the request is about: {shown}"
            if target(rule) is None:
                return no_faculty(rule, matched, how)
            text_words = set().union(*(hit_words(text, r["keywords"]) for r in matching)) if direct else set()
            confidence = "medium" if len(text_words) >= 2 else "low"
            where = " (the dean's office of your faculty)" if rule["department"] == STUDENT_DEAN else ""
            return {"department": target(rule), "rule": rule, "matched": matched, "confidence": confidence,
                    "reason": how + where}
        # a rule without keywords: the form's own office or its category's office
        if rule.get("form_code"):
            reason, confidence = "the office responsible for this form", "high"
        else:
            reason, confidence = f"the office for {rule.get('category')} requests", "medium"
        if rule["department"] == STUDENT_DEAN:
            if student_dean is None:
                return no_faculty(rule, [], "this request is handled by the dean's office")
            reason = "the dean's office of your faculty"
        return {"department": target(rule), "rule": rule, "matched": [], "confidence": confidence,
                "reason": reason}
    return {"department": default_department, "rule": None, "matched": [], "confidence": "low",
            "reason": f"no rule matched: the {_name(default_department, names)} "
                      f"will send it to the right office"}
