"""Small explicit constraints supplement the model; ambiguous wording stays conversational."""
import re
from datetime import date, timedelta

# These readings are forced onto Coach's proposal, so they must only fire when
# the words are unmistakable. Anything looser is left to Coach, who reads the
# whole message. A loose match here once pinned a half marathon on "tomorrow"
# for "a half marathon over the weekend. Tomorrow should be shorter."
_NEGATION = r"\b(?:no|don't|do not|not|cancel|instead of|shorter|skip|wrong|rather)\b"
_DAY = r"(?:today|tomorrow|tonight|monday|tuesday|wednesday|thursday|friday|saturday|sunday)"

def explicit_constraints(question, clock):
    text=question.lower()
    if re.search(_NEGATION, text) or '?' in text:
        return {}
    result={}
    for clause in re.split(r"[.!;\n]+", text):
        # "half marathon tomorrow" or "tomorrow ... half marathon", within one sentence and a few words.
        if re.search(r"half marathon\W+(?:\w+\W+){0,2}tomorrow\b|\btomorrow\W+(?:\w+\W+){0,4}half marathon", clause):
            tomorrow=date.fromisoformat(clock['tomorrow'])
            result['datedRunMiles']={tomorrow.isoformat():21.0975/1.609344}
            today=date.fromisoformat(clock['localDate'])
            result['weekOffset']=int(tomorrow.isocalendar()[:2]!=today.isocalendar()[:2])
        match=re.search(r'(?:around|about|roughly|target|total)\s+(\d+(?:\.\d+)?)\s*(?:mi(?:les)?\b|for (?:the )?week|weekly|$)',clause)
        if not match or not 0<=float(match.group(1))<=80:
            continue
        # "about 8 miles tomorrow" is one run, not the weekly total.
        one_run=re.match(r"\W*(?:\w+\W+){0,2}"+_DAY+r"\b", clause[match.end():]) or re.search(r"\b(?:run|long run|race)\s+(?:of\s+)?$", clause[:match.start()])
        weekly=re.search(r"\bweek(?:ly)?\b|\btotal\b", clause)
        if weekly or (not one_run and float(match.group(1))>=15):
            result['mileageMiles']=float(match.group(1))
    return result

def apply_constraints(preferences, constraints):
    result={**preferences}
    if 'mileageMiles' in constraints:result['mileageMiles']=constraints['mileageMiles']
    if constraints.get('datedRunMiles'):
        result['datedRunMiles']={**result.get('datedRunMiles',{}),**constraints['datedRunMiles']}
    if constraints.get('runDayMiles'):
        result['runDayMiles']={**result.get('runDayMiles',{}),**constraints['runDayMiles']}
        result['availableDays']=list(dict.fromkeys([*result.get('availableDays',[]),*constraints['runDayMiles']]))
        result['fullRestDays']=[d for d in result.get('fullRestDays',[]) if d not in constraints['runDayMiles']]
    return result
