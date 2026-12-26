import re

ABBREVIATIONS = ((r"\bst\b\.?", "saint"), (r"\bft\b\.?", "fort"), (r"\bmt\b\.?", "mount"))


def normalize(name):
    """Fold spelling variants, so 'St. Louis' and 'Saint Louis' match."""
    name = name.lower()
    for pattern, full in ABBREVIATIONS:
        name = re.sub(pattern, full, name)
    return re.sub(r"[^a-z]", "", name)


STATES = dict(
    pair.split(":")
    for pair in (
        "alabama:AL,alaska:AK,arizona:AZ,arkansas:AR,california:CA,colorado:CO,"
        "connecticut:CT,delaware:DE,districtofcolumbia:DC,florida:FL,georgia:GA,hawaii:HI,"
        "idaho:ID,illinois:IL,indiana:IN,iowa:IA,kansas:KS,kentucky:KY,louisiana:LA,maine:ME,"
        "maryland:MD,massachusetts:MA,michigan:MI,minnesota:MN,mississippi:MS,missouri:MO,"
        "montana:MT,nebraska:NE,nevada:NV,newhampshire:NH,newjersey:NJ,newmexico:NM,"
        "newyork:NY,northcarolina:NC,northdakota:ND,ohio:OH,oklahoma:OK,oregon:OR,"
        "pennsylvania:PA,rhodeisland:RI,southcarolina:SC,southdakota:SD,tennessee:TN,"
        "texas:TX,utah:UT,vermont:VT,virginia:VA,washington:WA,westvirginia:WV,"
        "wisconsin:WI,wyoming:WY"
    ).split(",")
)


def state_code(text):
    """'TX', 'tx' or 'Texas' -> 'TX'; None if it is not a state."""
    code = text.strip().upper()  # before normalize(), which reads "MT" as "Mount"
    return code if code in STATES.values() else STATES.get(normalize(text))
