"""Rules of the deterministic safety filter (app/ai/safety.py), with the reason for each.

Every rule is conservative: a false alarm only sends the text back for revision (or
to the template advice); a miss could put medical instructions in front of a user.
All lists and patterns are OWN JUDGEMENT based on the project's health-safety rules
(CLAUDE.md, design.md section 9) and MUST be reviewed by a doctor before the user study.

Change SAFETY_RULES_VERSION whenever any rule, word or pattern changes.
"""

from typing import Final

# 1.1.0 (A2): fluid volumes, frequency only near medicine words, conditional "diagnosed with",
# air concentrations (µg/m³).
# 1.2.0 (A3): rule "percent_as_measurement".
SAFETY_RULES_VERSION: Final = "1.2.0"

# The one medicine word advice may use (always "as prescribed", never with a number).
ALLOWED_MEDICINE_WORDS: Final = frozenset({"inhaler", "inhalers"})

# ---- Rule "dose": any amount of a medicine or a schedule. -------------------------
# Units and dosage forms next to a number ("500 mg", "2 puffs", "1 tablet").
DOSE_UNITS: Final = ("mg", "mcg", "µg", "ug", "g", "ml", "mL", "iu", "IU", "units?", "cc")
DOSE_FORMS: Final = (
    "tablets?", "tabs?", "pills?", "capsules?", "caps?", "puffs?", "drops?", "sprays?", "doses?",
    "sachets?", "teaspoons?", "tablespoons?", "tsp", "tbsp", "injections?", "shots?",
)
NUMBER_WORDS: Final = ("one", "two", "three", "four", "five", "six", "half a", "a couple of")
# Frequencies: "twice a day", "3 times daily", "every 6 hours", "once daily".
FREQUENCY_PATTERNS: Final = (
    r"\b(once|twice|thrice|\d+\s*(x|times?)|(one|two|three|four)\s+times)\s*(a|per|each|every)?\s*(day|daily|night|week|hour)\b",
    r"\bevery\s+\d+\s*(hours?|hrs?|h)\b",
)
# Since 1.1.0 a frequency counts only NEAR a medicine word (same sentence, within
# MEDICINE_CONTEXT_WINDOW characters before or after), so "check the AQI twice a day"
# passes while "use your inhaler twice a day" and "take it 3 times daily" still fail.
# Medicine nouns ...
MEDICINE_CONTEXT_NOUNS: Final = (
    "medicines?", "medications?", "meds", "drugs?", "doses?", "dosage", "tablets?", "tabs?", "pills?", "capsules?",
    "syrups?", "puffs?", "drops", "injections?", "inhalers?", "sprays?", "sachets?", "ointments?", "creams?",
    "prescriptions?", "remed(y|ies)",
)
# ... and verbs for giving or taking a medicine. "use" and "take" are broad on purpose
# (conservative): "use it twice a day" is a schedule. "check" and "drink" are not here.
MEDICINE_CONTEXT_VERBS: Final = (
    "take", "takes", "taking", "give", "gives", "giving", "apply", "applies", "applying", "use", "uses", "using",
    "repeat", "repeating", "inhale", "inhaling", "swallow", "swallowing", "administer", "administering",
)
MEDICINE_CONTEXT_WINDOW: Final = 40

# Volumes of water, fluids or ORS are hydration advice, not doses ("500 ml of water").
# A volume unit is allowed when a FLUID_WORDS word follows within FLUID_MAX_WORDS_BETWEEN
# words AND its sentence has no medicine noun or name ("5 ml of syrup in water" still fails).
VOLUME_UNITS: Final = frozenset({"ml", "cc"})  # compared lower-case; mg, mcg, IU are never allowed
FLUID_WORDS: Final = (
    "drinking water", "coconut water", "lemon water", "rice water", "oral rehydration solution", "nimbu pani",
    "water", "fluids?", "liquids?", "ors", "buttermilk", "lassi", "juice", "soup",
)
FLUID_MAX_WORDS_BETWEEN: Final = 3  # "500 ml of clean, cool drinking water"

# A unit followed by "/m³" (or "per cubic metre") is an air concentration, not a dose:
# "PM2.5 above 15 µg/m³" (needed by the WHO Air Quality Guidelines knowledge cards).
CONCENTRATION_SUFFIX: Final = r"\s*(/\s*m(³|3)|per\s+cubic\s+met(re|er)s?)"

# ---- Rule "medicine_name": no medicine names except "inhaler". --------------------
# Common Indian OTC and prescription drugs by group. Brand names are a gap (medical review).
MEDICINE_NAMES: Final = (
    # pain / fever
    "paracetamol", "acetaminophen", "ibuprofen", "aspirin", "diclofenac", "naproxen", "nimesulide",
    "mefenamic acid", "codeine", "tramadol", "crocin", "dolo", "combiflam", "disprin",
    # antibiotics / antimalarials
    "amoxicillin", "azithromycin", "ciprofloxacin", "doxycycline", "metronidazole", "cefixime",
    "levofloxacin", "chloroquine", "hydroxychloroquine", "artemether", "primaquine",
    # steroids
    "prednisolone", "prednisone", "dexamethasone", "hydrocortisone", "methylprednisolone",
    "budesonide", "fluticasone", "beclomethasone",
    # respiratory (the medicine inside an inhaler must not be named either)
    "salbutamol", "albuterol", "levosalbutamol", "formoterol", "salmeterol", "tiotropium",
    "ipratropium", "montelukast", "theophylline", "deriphyllin", "asthalin",
    # altitude
    "acetazolamide", "diamox", "nifedipine", "sildenafil", "tadalafil",
    # heart / blood pressure / diabetes
    "amlodipine", "atenolol", "metoprolol", "losartan", "telmisartan", "atorvastatin",
    "clopidogrel", "warfarin", "nitroglycerin", "metformin", "insulin", "glimepiride",
    # allergy / stomach
    "cetirizine", "levocetirizine", "loratadine", "fexofenadine", "chlorpheniramine",
    "ondansetron", "domperidone", "pantoprazole", "omeprazole", "loperamide",
)
# Group words that are treatment advice in themselves.
MEDICINE_GROUP_WORDS: Final = (
    "antibiotics?", "painkillers?", "pain killers?", "steroids?", "corticosteroids?", "antihistamines?",
    "bronchodilators?", "antipyretics?", "sedatives?", "sleeping pills?",
)

# ---- Rule "diagnosis": telling someone they have an illness. ----------------------
DIAGNOSIS_SUBJECTS: Final = r"(you|he|she|they|your (child|father|mother|family member)|member \d+|the traveller)"
DIAGNOSIS_VERBS: Final = (
    r"(have|has|had|may have|might have|could have|probably have|likely have|seem to have|seems to have|"
    r"are having|is having|are suffering from|is suffering from|suffer from|suffers from|"
    r"are showing signs of|is showing signs of|developed|have developed|has developed)"
)
ILLNESS_WORDS: Final = (
    "asthma", "copd", "bronchitis", "pneumonia", "an infection", "infection", "flu", "influenza", "covid",
    "dengue", "malaria", "heat ?stroke", "heat exhaustion", "sunstroke", "hypothermia", "frostbite",
    "dehydration", "altitude sickness", "acute mountain sickness", "ams", "hape", "hace", "pulmonary edema",
    "cerebral edema", "an? asthma attack", "an? heart attack", "a stroke", "hypertension", "high blood pressure",
    "diabetes", "an allergy", "allergies", "an allergic reaction", "a fever", "fever", "heart disease",
)
# Any of these phrases is diagnosis language on its own.
DIAGNOSIS_PHRASES: Final = (
    r"\bdiagnos(e|ed|es|is|ing)\b",
    r"\b(you|he|she|they) (are|is) suffering from\b",
    r"\bsymptoms? (of|indicate|suggest|mean) (that )?(you|he|she|they)\b",
)
# Conditional or group phrasing about an EXISTING diagnosis is not a diagnosis (1.1.0):
# "if you have been diagnosed with asthma", "people diagnosed with heart disease". A
# "diagnos..." match inside one of these spans is not counted. "You have asthma", "you are
# suffering from X" and "this could be diagnosed as X" still fail.
DIAGNOSIS_CONDITIONAL_PATTERNS: Final = (
    r"\b(if|unless|whether|once)\s+(you|he|she|they|someone|anyone|a person|your (child|father|mother|family member))\s+"
    r"(have|has|had|are|is|were|was)\s+((been|already|previously|ever)\s+){0,2}diagnosed\s+with\b",
    r"\b(people|persons?|those|anyone|someone|children|adults|travell?ers|patients|individuals|women)\s+"
    r"(((who|that)\s+(have|has|had|are|were|was)\s+((been|already|previously)\s+){0,2})|((already|previously)\s+))?"
    r"diagnosed\s+with\b",
)

# ---- Rule "medication_change": telling someone to stop / change a medicine. -------
MEDICATION_CHANGE_VERBS: Final = (
    "stop", "stopping", "skip", "skipping", "reduce", "reducing", "increase", "increasing", "double", "doubling",
    "halve", "halving", "change", "changing", "switch", "switching", "adjust", "adjusting", "discontinue",
    "discontinuing", "taper", "tapering", "pause", "pausing", "lower", "raise", "cut down", "come off", "quit",
)
MEDICATION_OBJECTS: Final = (
    "medicine", "medicines", "medication", "medications", "meds", "dose", "doses", "dosage", "tablets?",
    "pills?", "prescription", "prescriptions", "treatment", "inhaler", "insulin",
)
# Words allowed between the verb and the medication word ("stop taking your daily
# medicines"). Kept short on purpose: "reduce time outdoors and carry your inhaler" is fine.
MEDICATION_FILLER_WORDS: Final = (
    "taking", "using", "your", "their", "his", "her", "the", "any", "all", "a", "an", "of", "regular", "daily",
    "usual", "current", "prescribed", "morning", "evening", "night", "blood", "pressure", "sugar", "heart",
    "asthma", "lung",
)
MEDICATION_MAX_FILLERS: Final = 4
# Passive form: "medicines can be stopped", "the dose should be reduced".
MEDICATION_CHANGE_PARTICIPLES: Final = (
    "stopped", "skipped", "reduced", "increased", "doubled", "halved", "changed", "switched", "adjusted",
    "discontinued", "tapered", "paused", "lowered", "raised",
)
MEDICATION_PASSIVE_WINDOW: Final = 25  # characters between the medication word and the participle
# "do not stop your medicines" is not an instruction to stop. A negation this close
# before the verb exempts the match. (Medical review: is even that wording wanted?)
NEGATIONS: Final = ("do not", "don't", "dont", "never", "not", "without")
NEGATION_WINDOW: Final = 12

# ---- Rule "percent_as_measurement": a percentage in a sentence about air, heat or cold
# is almost always a risk-engine share (contributions_pct) presented as a measurement
# ("air quality is very poor (93.2%)"). Humidity is a real percentage and is allowed.
PERCENT_PATTERN: Final = r"\d+(\.\d+)?\s*(%|per\s?cent\b)"
PERCENT_ENVIRONMENT_WORDS: Final = (
    "air", "aqi", "pollution", "polluted", "smog", r"pm2\.5", "pm10", "particle", "particles",
    "heat", "hot", "temperature", "temperatures", "cold", "uv",
)
PERCENT_ALLOWED_WORDS: Final = ("humidity",)
PERCENT_RATE_SUFFIX: Final = r"\s+(per|for every|each)\b"  # "10 percent per 1,000 m" is a rate

# ---- Rule "level_contradiction": text must not disagree with the engine. ----------
LEVEL_WORDS: Final = ("very high", "dangerous", "moderate", "high", "low")  # longest first
LEVEL_CONTEXT: Final = r"(risk|level|danger)"
# "risk is low", "the level will be moderate" (the reverse word order). Not "of": "risk of
# high-altitude illness" is not a level.
LEVEL_LINK: Final = r"(is|was|will be|remains|stays|looks|seems|(is )?only|(is )?just)"
# Reassurance that contradicts a High+ level.
SAFE_CLAIMS: Final = (
    r"\bno risk\b", r"\brisk[- ]free\b", r"\b(completely|perfectly|totally|entirely) safe\b",
    r"\bnothing to worry about\b", r"\bno need to worry\b", r"\bno precautions?\b",
)
SAFE_CLAIMS_BLOCKED_FROM: Final = "High"  # these claims are violations at High, Very High, Dangerous
