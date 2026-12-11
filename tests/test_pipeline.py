import hashlib, json, unittest
from collections import Counter

def digest(value):
    raw=json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()
    return hashlib.sha256(raw).hexdigest()

def summarize(probes):
    countries=Counter(p.get("country") for p in probes if p.get("country"))
    asns=Counter(p.get("asn_v4") for p in probes if p.get("asn_v4"))
    return {"probe_count":len(probes),"anchor_count":sum(bool(p.get("is_anchor")) for p in probes),
            "country_count":len(countries),"countries":[{"code":k,"probes":v} for k,v in countries.most_common()],
            "asns":[{"asn":int(k),"probes":v} for k,v in asns.most_common(50)]}

class SnapshotTests(unittest.TestCase):
    def test_digest_is_independent_of_mapping_order(self):
        self.assertEqual(digest({"a":1,"b":2}),digest({"b":2,"a":1}))
    def test_aggregation_counts_countries_asns_and_anchors(self):
        data=[{"country":"IN","asn_v4":64500,"is_anchor":True},{"country":"IN","asn_v4":64500},{"country":"DE","asn_v4":64501}]
        result=summarize(data)
        self.assertEqual(result["probe_count"],3)
        self.assertEqual(result["anchor_count"],1)
        self.assertEqual(result["country_count"],2)
        self.assertEqual(result["countries"][0],{"code":"IN","probes":2})
    def test_empty_data_is_not_a_valid_publishable_snapshot(self):
        self.assertEqual(summarize([])["probe_count"],0)

if __name__=="__main__": unittest.main()
