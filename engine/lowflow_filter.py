"""Filter the NDMC Drought Impact Reporter down to impacts observed in rivers, lakes, reservoirs and groundwater,
i.e. hydrological drought and low flow, and extract the fields a later gage-linking step needs.

Every rule is a named regular expression so the dictionary can be reviewed and changed in one place.
Text is matched on title plus description (lower case for most rules; case kept for named water bodies).
"""
import re
import numpy as np
import pandas as pd

# ---------------------------------------------------------------- water-body names (case sensitive, on the original text)
WB_TYPES = r"(?:River|Rivers|Creek|Creeks|Stream|Brook|Bayou|Fork|Branch|Run|Kill|Wash|Arroyo|Slough|Canal|Ditch|Lake|Lakes|Reservoir|Pond|Springs?|Falls|Rapids|Strait|Sound|Bay|Delta|Aquifer)"
RE_WATERBODY = re.compile(r"\b((?:(?:St\.|[A-Z][A-Za-z'\-]+|of|the|de)\s){1,4}" + WB_TYPES + r")\b")
RE_RIO = re.compile(r"\b(Rio\s(?:Grande|Chama|Hondo|Puerco|Salado|San Jose|Ruidoso|Bonito|Pecos|Felix|Brazos|Penasco|Blanco|Frio|Nueces|Guadalupe|Conchos|Yaque|Negro|Verde|Santa Cruz|Sonoyta|Tularosa|Mimbres|Gila|Pueblo|Lucio|Culebra|Costilla|Vallecitos|Ojo Caliente))\b")
RE_LAKE_FIRST = re.compile(r"\b((?:Lake|Reservoir|Lago)\s(?:of the\s)?[A-Z][A-Za-z'\-]+(?:\s[A-Z][a-z]+)?)\b")
NOT_WATERBODY_FIRST = {"The", "In", "At", "On", "Of", "By", "For", "From", "To", "Along", "Near", "Upper", "Lower", "A", "An", "And", "Or", "Only", "But", "As", "With", "Into", "Over",
                       "County", "Counties", "Drought", "Water", "State", "States", "Valley", "Basin", "City", "Town", "Dam", "Low", "High", "Dry", "Both", "Since", "When", "While", "Because",
                       "Little", "Big", "North", "South", "East", "West", "Middle", "Upper", "Lower"}
KEEP_MODIFIERS = {"Little", "Big", "North", "South", "East", "West", "Middle", "Upper", "Lower", "Lake", "New", "Old", "Grand", "Great", "Fall", "Salt", "Sand", "Mud", "Bear", "Deer", "Elk", "Clear", "Black", "White", "Red", "Green", "Blue", "Dry", "Wet", "Rock", "Cedar", "Walnut"}
PLACE_NOT_WATER = re.compile(r"\b(?:Battle Creek|Walnut Creek|Fall River County|Fall River|Rock Island|Grand Rapids|Cedar Rapids|Great Falls|Sioux Falls|Idaho Falls|Wichita Falls|Niagara Falls|Falls Church|Lake County|Lake City|Lake Charles|Lake Havasu City|Salt Lake City|Lake Forest|Lake Worth|River Falls|Lake Jackson|Spring Hill|Spring Valley|Springfield|Silver Spring|Palm Springs|Colorado Springs|Hot Springs|Rock Springs|Big Spring|Coral Springs|Lake Placid|Deer Creek|Mill Creek|Klamath Falls|Salt Lake City|Salt Lake Tribune|Salt Lake County|Steamboat Springs|Glenwood Springs|Pagosa Springs|Manitou Springs|Harbor Springs|Bear Valley Springs|Holly Springs|Dripping Springs|Twin Falls|Post Falls|Cuyahoga Falls|Chagrin Falls|Marble Falls|Granite Falls|Seneca Falls|Lake Havasu|Lake Elsinore|Lake Oswego|Lake Zurich|Lake Geneva|Lake Mary|Lake Wales|Lake Stevens|Lake Forest|Lake Ozark|Lake Villa|Lake Bluff|Moses Lake|Clear Lake City|Lake Tahoe Basin|Lake Tahoe Area)\b")
PLACE_NOT_WATER_LOWER = re.compile(PLACE_NOT_WATER.pattern.lower() + r"|\blake county\b|\blake city\b|\bsalt lake\b|\briver county\b|\briver city\b|\briverside\b|\bfall river\b|\bcreek county\b|\b[a-z]+ creek,? (?:michigan|mich\.|texas|arizona|ariz\.|nebraska|neb\.)\b")
RE_FLOW_NUMBER = re.compile(r"(\d[\d,\.]*\s*(?:cfs|cubic feet per second|cubic feet a second))", re.I)
RE_PCT_NORMAL = re.compile(r"(\d{1,3}\s*(?:percent|%)\s*(?:of|below)\s*(?:normal|average|median|its normal|the normal))", re.I)
RE_STAGE_FT = re.compile(r"((?:minus\s)?-?\d[\d\.]*\s*(?:feet|foot|ft)\b[^\.;]{0,40}?(?:below|under)\s[^\.;]{0,30}?(?:normal|average|full pool|pool|flood stage|zero|gauge|gage|datum|sea level))", re.I)
RE_RECORD_LOW = re.compile(r"(record low|lowest (?:level|flow|stage|reading|point)?[^\.;]{0,25}?(?:since|in) \d{4}|all-time low|historic low|lowest on record|lowest ever)", re.I)
RE_LOWEST_SINCE = re.compile(r"(?:lowest|record low)[^\.;]{0,40}?(?:since|in)\s((?:19|20)\d{2})", re.I)

# ---------------------------------------------------------------- rule dictionary (lower case text)
# class, tier, pattern, note
RULES = [
    # Tier 1: streamflow and river condition
    ("streamflow_terms", 1, r"\bstream ?flows?\b|\blow[- ]flows?\b|\bfresh ?water (?:flows?|inflows?)\b|\binflows?\b[^\.;]{0,40}\b(?:lake|reservoir|bay|estuary|river|below|low|percent)|\binsufficient (?:freshwater |river )?flows?\b|\bflows? (?:into|to) the (?:bay|estuary|gulf|lake|reservoir|delta|sea|ocean)|\bdepth of the (?:river|creek|stream)|\b(?:river|creek|stream)s? (?:is|was|are|were) suffering|\bbase ?flows?\b|\binstream flows?\b|\bin-stream\b|\bminimum flows?\b|\bflow targets?\b|\bflow requirements?\b|\bflow of the (?:river|creek|stream)|\briver(?:'s)? flow|\bstream(?:'s)? flow|\bcreek(?:'s)? flow|\bflows? (?:in|on|of) the [a-z\. ]{0,30}?(?:river|creek|stream|fork|bayou|brook)|\bflows? (?:is|are|was|were|has|have|had|dropped|fell|declined|decreased|reduced|slowed|diminish)|\breduced flows?\b|\blow(?:er)? flows?\b|\bflows? (?:below|under|at) [^\.;]{0,25}?(?:normal|average|median|percent|cfs)|\bdischarge (?:of|in|at|on) the [a-z ]{0,30}?(?:river|creek|stream)|\bcfs\b|\bcubic feet (?:per|a) second|\bgauge height|\bgage height|\briver stage\b|\bstage of the (?:river|creek)|\bstreamgage|\bstream gage|\bstreamgauge|\bflow gauge|\bflow gage|\bpercent of (?:normal|average|median) flow",
     "explicit streamflow language"),
    ("river_low", 1, r"\b(?:river|creek|stream|brook|bayou|fork|branch|tributar(?:y|ies)|rio)s?\b[^\.;]{0,60}?\b(?:low|lower|lowest|record low|below normal|below average|shallow|dropping|dropped|falling|fell|receding|receded|dwindl\w*|diminish\w*|shrink\w*|shrunk|declin\w*|trickl\w*|stagnant|warm|exposed|sandbars?|sand bars?|mud ?flats?|narrow|sluggish|barely)\b|\b(?:low|lower|lowest|record low|below normal|below average|shallow|dropping|dropped|falling|fell|receding|dwindling|diminished|shrinking|declining|stagnant|exposed)\b[^\.;]{0,40}?\b(?:river|creek|stream|brook|bayou|fork|branch|tributar(?:y|ies)|rio)s?\b|\briver levels?\b|\bstream levels?\b|\bcreek levels?\b|\bwater levels? (?:in|on|of) the [a-z\. ]{0,30}?(?:river|creek|stream|bayou)|\blevel of the (?:river|creek|stream)|\briver (?:is|was|are|were|has|had|have) (?:so |very |extremely |too )?(?:low|shallow|dry)",
     "river or stream named next to a low or falling condition"),
    ("dry_streams", 1, r"\b(?:river|creek|stream|brook|bayou|fork|branch|tributar(?:y|ies)|channel|riverbed|river bed|streambed|stream bed|creek bed|arroyo|wash)s?\b[^\.;]{0,50}?\b(?:ran dry|run dry|runs dry|running dry|dried up|dries up|drying up|dry(?:ing)? up|gone dry|went dry|goes dry|going dry|is dry|are dry|was dry|were dry|bone dry|completely dry|dried out|no flow|zero flow|stopped flowing|ceased (?:to flow|flowing)|quit flowing|not flowing|no longer flow\w*|isolated pools|disconnected pools|stagnant pools|puddles)\b|\b(?:dry|dried|empty)\s(?:river ?beds?|stream ?beds?|creek ?beds?|channels?|creeks?|streams?|rivers?|arroyos?|washes)\b|\bnot (?:a|any) (?:flow|water) in the (?:river|creek|stream)",
     "stream or river that has stopped flowing"),
    ("navigation", 1, r"\bnavigation (?:on|along|of|channel|industry|restriction|season|season|has|is|was|were|will)\b|\briver navigation|\bnavigable|\bnavigat\w*\b[^\.;]{0,40}\b(?:river|channel|barge|vessel|boat|ship|lock|waterway)|\b(?:river|channel|barge|vessel|boat|ship|lock|waterway)s?\b[^\.;]{0,40}\bnavigat\w*|\bbarges?\b|\btow ?boats?\b|\btows? (?:of|on|were|are|was|is)\b|\bchannel depth|\bdraft (?:restriction|limit|reduc)\w*|\bdredg\w*|\block and dam\b|\blocks? and dams?\b|\bshipping (?:on|along|channel|lane|traffic)|\briver traffic|\bcommercial (?:traffic|vessels|shipping)|\bvessels? (?:ran aground|grounded|stuck)|\bran aground|\brun aground|\bgrounded (?:barge|boat|tow)|\bcoast guard\b[^\.;]{0,60}\b(?:river|channel|low water)|\bferr(?:y|ies)\b[^\.;]{0,60}\b(?:river|low water|water level)",
     "navigation, barges, channel depth"),
    ("hydropower", 1, r"\bhydro-?power|\bhydro-?electric|\bhydro ?generation|\bhydro plants?\b|\bhydro production|\bpower generation\b[^\.;]{0,60}\b(?:dam|river|reservoir|lake|water|flow)|\bturbines?\b[^\.;]{0,60}\b(?:dam|river|water|flow)|\bgenerat\w+ (?:at|from) (?:the )?[a-z ]{0,25}dam\b",
     "hydropower generation"),
    ("instream_ecology", 1, r"\bfish kills?\b|\bdead fish\b|\bfish (?:died|dying|die-?off|deaths?|mortalit\w*|stranded|stranding|rescue[sd]?|salvage)\b|\bstranded fish|\bkilled (?:thousands|hundreds|millions)? ?(?:of )?fish|\bsalmon\b|\bsteelhead\b|\btrout\b|\bsturgeon\b|\bpaddlefish\b|\bmussels?\b|\bspawn\w*|\bwater temperatures?\b|\bdissolved oxygen\b|\boxygen levels?\b|\balgae\b|\balgal\b|\bfish passage\b|\bfish ladder|\bhatcher(?:y|ies)\b[^\.;]{0,60}\b(?:river|creek|stream|water|flow)|\baquatic (?:life|species|habitat)|\bendangered (?:fish|species)[^\.;]{0,40}\b(?:river|creek|stream|flow)",
     "fish, water temperature, oxygen, aquatic habitat"),
    ("river_recreation", 1, r"\bboat ramps?\b|\bboat launch\w*|\bboating\b|\bboaters?\b|\bcanoe\w*|\bkayak\w*|\brafting\b|\brafters?\b|\bwhitewater\b|\bfloat trips?\b|\bfloaters?\b|\btubing\b|\btubers?\b|\bpaddl\w+\b|\boutfitters?\b|\briver guides?\b|\bmarinas?\b|\bdocks?\b[^\.;]{0,50}\b(?:low|water level|lake|river|dry|high and dry)|\bswimming (?:hole|area|beach)|\bfishing access|\bfishing (?:has|is|was) (?:poor|bad|slow)|\banglers?\b[^\.;]{0,60}\b(?:river|creek|stream|lake|flow|low water)",
     "boating, paddling, fishing access"),
    ("water_rights_diversions", 1, r"\bwater rights?\b|\bcurtail\w*|\bpriority calls?\b|\bsenior (?:water )?rights?|\bjunior (?:water )?rights?|\bdiversions?\b|\bdivert\w*\b[^\.;]{0,40}\b(?:river|creek|stream|water|flow)|\bwithdraw\w*\b[^\.;]{0,50}\b(?:river|creek|stream|lake|reservoir|aquifer|groundwater)|\bintakes?\b|\bpump\w* (?:from|out of|water from) the [a-z ]{0,25}?(?:river|creek|stream|lake|reservoir)|\birrigation (?:canal|ditch|district|water)s?\b[^\.;]{0,60}\b(?:river|creek|stream|reservoir|lake|flow|dry|shut|cut|curtail|allocation|allotment)|\b(?:canal|ditch)s? (?:ran|run|went|is|are|was|were|going) dry|\ballocations?\b[^\.;]{0,50}\b(?:river|reservoir|lake|project|irrigation|acre-?feet)|\bacre-?feet\b|\bwater (?:deliver(?:y|ies)|allotments?)\b",
     "water rights, diversions, withdrawals, intakes"),
    ("water_supply_surface", 1, r"\b(?:water (?:supply|supplies|utility|utilities|treatment|plant|system|intake|source))\b[^\.;]{0,80}\b(?:river|creek|stream|reservoir|lake|intake|pump)|\b(?:river|creek|stream|reservoir|lake)s?\b[^\.;]{0,80}\b(?:water (?:supply|supplies|treatment|plant|system|source|utility))|\bsalt ?water intrusion|\bsalt wedge|\bsalinity\b|\bchloride\b|\bsea ?water\b[^\.;]{0,60}\b(?:river|intake|upstream|up the river)|\bdays? of (?:water )?supply (?:left|remaining)|\bran out of water\b|\brun out of water\b|\bno water (?:left|in the)",
     "water supply drawn from rivers and reservoirs, saltwater intrusion"),
    # Tier 2: storage and groundwater (hydrological drought, not streamflow itself)
    ("lake_reservoir_levels", 2, r"\b(?:lake|reservoir|pool|impoundment)s? (?:levels?|elevations?|storage|volume|capacity)\b|\b(?:levels?|elevations?) (?:of|at|in|on) (?:the )?[a-z\. ]{0,30}?(?:lake|reservoir|pool)s?\b|\b(?:lake|reservoir)s?\b[^\.;]{0,60}\b(?:feet|foot|ft)\b[^\.;]{0,30}\b(?:below|under|down|low|lower)\b|\b(?:feet|foot|ft) below (?:full|normal|conservation|flood)? ?pool\b|\bpercent (?:full|of capacity|of (?:its|normal|full) capacity)\b|\bconservation pool\b|\bfull pool\b|\bdead pool\b|\b(?:lake|reservoir)s?\b[^\.;]{0,60}\b(?:record low|lowest|dropping|dropped|drops?|falling|fell|receding|shrink\w*|shrank|drained|drawn down|drawdown|nearly empty|almost empty|empty|dry|dried|low)\b|\b(?:low|lowest|record low|dropping|falling|shrinking|receding|dwindling|drained|empty|dry)\b[^\.;]{0,30}\b(?:lake|reservoir)s?\b|\bdepth of the (?:lake|reservoir)|\bstorage (?:in|at|of) (?:the )?(?:lake|reservoir)s?\b|\bexposed (?:shoreline|lake ?bed|lakebed|mud)|\blake ?bed\b|\bshoreline (?:has|had|is|was) (?:receded|retreated|moved|expanded)|\bshorelines? (?:expand|retreat|reced)\w*|\bwater storage\b|\bstorage (?:levels?|in the reservoir)|\breservoirs? (?:at|is|are|was|were|hold|holding|contain\w*|stand\w*|sit\w*) [^\.;]{0,20}?(?:\d{1,3} ?percent|\d{1,3}%)",
     "lake and reservoir levels and storage"),
    ("groundwater_springs", 2, r"\bwells?\b[^\.;]{0,40}?\b(?:went|ran|run|running|going|goes|is|are|was|were|gone|dried|dries|drying|became|become|turned) (?:completely |bone )?dry\b|\bdry wells?\b|\bwells? (?:dried|drying) up|\bwells? (?:levels?|depths?|failures?|failed|failing)\b|\bwell (?:drillers?|drilling)\b|\bwater wells?\b|\bdomestic wells?\b|\bprivate wells?\b|\bresidential wells?\b|\birrigation wells?\b|\bwell water\b|\bwells? (?:are|is|were|was) (?:running|going|getting) (?:low|dry)|\bdeepen\w* (?:their |the |a )?wells?|\bdrill\w* (?:deeper|new) wells?|\bgroundwater\b|\bground water\b|\baquifers?\b|\bwater tables?\b|\bsprings? (?:have|has|had|is|are|was|were) (?:gone|run|running|dried|drying|stopped|ceased|quit|dry|low)\w*|\bsprings? (?:dried|drying|stopped|ceased|quit|went|ran|run) \w*|\bspring[- ]fed\b|\bspring flows?\b|\bflow (?:of|from|at) (?:the )?[a-z ]{0,25}springs?\b|\bartesian\b|\bseeps?\b[^\.;]{0,30}\bdry",
     "groundwater levels, wells and springs"),
]
COMPILED = [(name, tier, re.compile(pat), note) for name, tier, pat, note in RULES]

# contexts that make a river or flow word something else
FALSE_FRIENDS = re.compile(r"\blow[- ]flow (?:fixtures?|toilets?|shower\w*|faucets?|appliances?|devices?|plumbing|nozzles?|aerators?)|\bcash flows?\b|\btraffic flows?\b|\bwork ?flows?\b|\bflow of (?:traffic|money|funds|goods|information|people|visitors|tourists|customers|cash|revenue|business)|\bstream of (?:income|revenue|money|customers|visitors)|\brevenue streams?\b|\bincome streams?\b|\bstreaming\b|\blive ?stream|\bmain ?stream\b|\bbranch(?:es)? of (?:the )?(?:bank|government|service|military|library)|\bfork (?:in the road|lift|over)|\btow trucks?\b|\bbank branch")
WET_CONTEXT = re.compile(r"\bflood\w*|\bheavy rains?\b|\btorrential\b|\bdownpour|\bnitrate\b|\bstorm ?water|\brunoff (?:carried|washed|brought)|\brains? (?:ended|broke|eased|relieved|returned)|\bdrought (?:is|was|has) (?:over|ended|broken)|\bafter (?:the )?drought")
DROUGHT_STAGE = re.compile(r"\bstage (?:\d|one|two|three|four|five)\b|\bdrought stage\b|\bstage of (?:the )?drought|\bstages? of water (?:restriction|conservation)")
RIVER_WORD = re.compile(r"\b(?:river|creek|stream|brook|bayou|fork|branch|tributar(?:y|ies)|rio|arroyo|wash|channel|riverbed|streambed)s?\b")
LAKE_WORD = re.compile(r"\b(?:lake|reservoir|pond|impoundment|pool)s?\b")
GW_WORD = re.compile(r"\b(?:wells?|aquifers?|groundwater|ground water|springs?|water table)\b")
GENERIC_LOW = re.compile(r"\blow water\b|\bwater levels?\b|\blow(?:er|est)? (?:water )?levels?\b|\bwater (?:is|was|has been) (?:low|scarce)\b")


def waterbodies(text):
    """Named rivers, creeks, lakes and reservoirs in the original-case text."""
    if not isinstance(text, str):
        return []
    text = PLACE_NOT_WATER.sub(" ", text)
    found = []
    for m in RE_WATERBODY.finditer(text):
        name = re.sub(r"\s+", " ", m.group(1)).strip()
        parts = name.split()
        # strip leading function words and sentence fragments, but keep directional and size modifiers
        while len(parts) > 1 and (parts[0] in NOT_WATERBODY_FIRST and parts[0] not in KEEP_MODIFIERS or parts[0].lower() in {"of", "the", "de", "and"}):
            parts = parts[1:]
        name = " ".join(parts)
        if len(parts) >= 2 and parts[-1] not in ("Lakes", "Rivers", "Creeks") and not name.endswith(" Valley"):
            found.append(name)
    TRAIL_STOP = {"State", "City", "County", "Tribune", "Marina", "Park", "High", "Road", "Water", "Authority", "District", "Dam", "Area", "Basin",
                  "Region", "Project", "Hydroelectric", "Power", "Company", "Resort", "Bridge", "Highway", "Fire", "School", "Municipal", "Utility",
                  "Association", "Drought", "Management", "Conservancy", "Watershed", "Township", "Village", "Elementary", "Ranch", "Golf", "Country"}
    for m in RE_LAKE_FIRST.finditer(text):
        parts = m.group(1).strip().split()
        while len(parts) > 2 and parts[-1] in TRAIL_STOP:
            parts = parts[:-1]
        if len(parts) >= 2 and parts[-1] not in TRAIL_STOP and parts[1] not in TRAIL_STOP:
            found.append(" ".join(parts))
    for m in RE_RIO.finditer(text):
        found.append(m.group(1).strip())
    out, seen = [], set()
    for n in found:
        if n.startswith("Rio ") and n.endswith(" River"):
            n = n[:-6]                                    # Rio Grande River -> Rio Grande
        if n.split()[-1] in ("Fork", "Branch", "Run", "Kill", "Wash") and len(n.split()) == 2 and n.split()[0] in ("North", "South", "East", "West", "Middle", "Upper", "Lower"):
            continue                                      # North Fork alone names nothing
        k = n.lower()
        if k not in seen:
            seen.add(k); out.append(n)
    return out


def classify(title, description):
    """Return a dict of rule hits, tier, confidence and extracted numbers for one record."""
    raw = f"{title or ''}. {description or ''}"
    t = raw.lower()
    t_clean = DROUGHT_STAGE.sub(" ", FALSE_FRIENDS.sub(" ", PLACE_NOT_WATER_LOWER.sub(" ", t)))
    hits = {}
    for name, tier, rx, _ in COMPILED:
        m = rx.search(t_clean)
        if m:
            hits[name] = (tier, m.group(0)[:60])
    wbs = waterbodies(raw)
    has_water_ctx = bool(RIVER_WORD.search(t_clean) or LAKE_WORD.search(t_clean) or GW_WORD.search(t_clean) or re.search(r"\b(?:canal|ditch|dam|hatchery|waterway|channel|intake|cfs|bay|estuary|sound|delta|gulf)s?\b", t_clean))
    for weak in ("water_rights_diversions", "river_recreation", "instream_ecology", "water_supply_surface"):
        if weak in hits and not has_water_ctx:
            hits.pop(weak)                      # these words appear in many non-river stories; keep only with a water body context
    if "hydropower" in hits and not has_water_ctx:
        hits["hydropower"] = (2, hits["hydropower"][1])   # hydropower with no river mentioned is a storage story: tier 2
    tier1 = [k for k, (tr, _) in hits.items() if tr == 1]
    tier2 = [k for k, (tr, _) in hits.items() if tr == 2]
    has_river_word = bool(RIVER_WORD.search(t_clean))
    has_lake_word = bool(LAKE_WORD.search(t_clean))
    has_gw_word = bool(GW_WORD.search(t_clean))
    # a named water body plus a generic low-water statement counts as river or lake condition
    if wbs and not hits and GENERIC_LOW.search(t_clean):
        if has_river_word:
            hits["river_low"] = (1, "named water body + low water"); tier1.append("river_low")
        elif has_lake_word:
            hits["lake_reservoir_levels"] = (2, "named water body + low water"); tier2.append("lake_reservoir_levels")
    # domain: where the impact is observed. river = streamflow; lake = reservoirs and lakes; estuary; groundwater
    river_classes = {"streamflow_terms", "river_low", "dry_streams", "navigation"}
    domains = []
    if (set(hits) & river_classes) or (has_river_word and tier1):
        domains.append("river")
    if "lake_reservoir_levels" in hits or (has_lake_word and (tier1 or "hydropower" in hits)):
        domains.append("lake_reservoir")
    if re.search(r"\b(?:bay|estuary|sound|delta)\b", t_clean) and (("water_supply_surface" in hits and re.search(r"salinity|salt ?water|salt wedge|sea ?water", t_clean)) or "instream_ecology" in hits) and not domains:
        domains.append("estuary")
    if "groundwater_springs" in hits:
        domains.append("groundwater")
    if "hydropower" in hits and not domains:
        domains.append("lake_reservoir")
    if hits and not domains:
        domains.append("river" if has_river_word else ("lake_reservoir" if has_lake_word else "unspecified"))
    # tier follows the domain: 1 river, 2 lake, reservoir or estuary, 3 groundwater only
    if not hits:
        tier = 0
    elif "river" in domains:
        tier = 1
    elif "lake_reservoir" in domains or "estuary" in domains or "unspecified" in domains:
        tier = 2
    else:
        tier = 3
    n_classes = len(hits)
    if tier == 0:
        conf = "none"
    elif n_classes >= 2 and (wbs or has_river_word or has_lake_word or has_gw_word):
        conf = "high"
    elif n_classes >= 2 or wbs:
        conf = "medium"
    else:
        conf = "low"
    # single weak classes that often fire without any water body: downgrade
    weak_only = set(hits) <= {"instream_ecology", "river_recreation", "water_rights_diversions"}
    if tier == 1 and weak_only and not (wbs or has_river_word or has_lake_word):
        conf = "low"
    return {
        "tier": tier, "domain": ";".join(domains), "confidence": conf, "n_classes": n_classes,
        "classes": ";".join(sorted(hits)),
        "matched_text": " | ".join(f"{k}: {v[1]}" for k, v in hits.items()),
        "waterbodies": "; ".join(wbs), "n_waterbodies": len(wbs),
        "mentions_river": has_river_word, "mentions_lake_reservoir": has_lake_word, "mentions_groundwater": has_gw_word,
        "wet_context": bool(WET_CONTEXT.search(t)),
        "flow_cfs_text": "; ".join(dict.fromkeys(m.group(1).strip() for m in RE_FLOW_NUMBER.finditer(raw))),
        "percent_of_normal_text": "; ".join(dict.fromkeys(m.group(1).strip() for m in RE_PCT_NORMAL.finditer(raw))),
        "stage_text": "; ".join(dict.fromkeys(m.group(1).strip() for m in RE_STAGE_FT.finditer(raw)))[:200],
        "record_low_text": "; ".join(dict.fromkeys(m.group(1).strip() for m in RE_RECORD_LOW.finditer(raw)))[:200],
        "lowest_since_year": (RE_LOWEST_SINCE.search(raw).group(1) if RE_LOWEST_SINCE.search(raw) else ""),
    }


def classify_frame(df, title_col="title", desc_col="description"):
    rows = [classify(a, b) for a, b in zip(df[title_col].values, df[desc_col].values)]
    return pd.DataFrame(rows, index=df.index)


def rule_table():
    return pd.DataFrame([{"class": n, "tier": t, "what it catches": note, "pattern": p} for n, t, p, note in RULES])
