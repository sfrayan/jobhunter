"""Normalisation et vocabulaire technique partagés par le score et le contrôle qualité."""
import re
import unicodedata


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.replace("’", "'")).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s.lower()).strip()


# nom canonique -> variantes (déjà normalisées). Sert à reconnaître une même compétence.
TECH = {
    "windows server": ["windows server", "win server"], "windows": ["windows 10", "windows 11", "windows"],
    "linux": ["linux", "debian", "ubuntu", "red hat", "rhel", "centos"], "macos": ["macos", "mac os"],
    "active directory": ["active directory", "azure ad", "entra id", "azure active directory"], "gpo": ["gpo", "strategies de groupe"],
    "microsoft 365": ["microsoft 365", "office 365", "o365", "m365"], "exchange": ["exchange"],
    "intune": ["intune"], "sccm": ["sccm", "mecm"], "azure": ["azure"], "aws": ["aws"], "gcp": ["gcp"],
    "vmware": ["vmware", "vsphere", "esxi"], "hyper-v": ["hyper-v", "hyperv"], "proxmox": ["proxmox"],
    "docker": ["docker"], "kubernetes": ["kubernetes", "k8s"], "ansible": ["ansible"], "terraform": ["terraform"],
    "cisco": ["cisco"], "fortinet": ["fortinet", "fortigate"], "stormshield": ["stormshield"],
    "palo alto": ["palo alto"], "pfsense": ["pfsense"], "tcp/ip": ["tcp/ip", "tcp ip"], "dns": ["dns"],
    "dhcp": ["dhcp"], "vlan": ["vlan", "vlans"], "vpn": ["vpn"], "wifi": ["wifi", "wi-fi"], "voip": ["voip", "toip"],
    "pare-feu": ["pare-feu", "parefeu", "firewall"], "glpi": ["glpi"], "servicenow": ["servicenow"],
    "jira": ["jira"], "itil": ["itil"], "powershell": ["powershell"], "python": ["python"], "bash": ["bash"],
    "sql": ["sql", "mysql", "postgresql"], "php": ["php"], "java": ["java"], "javascript": ["javascript"],
    "zabbix": ["zabbix"], "nagios": ["nagios"], "centreon": ["centreon"], "grafana": ["grafana"],
    "wireshark": ["wireshark"], "siem": ["siem", "splunk", "wazuh"], "edr": ["edr"], "veeam": ["veeam"],
    "virtualbox": ["virtualbox"], "snort": ["snort"], "nessus": ["nessus"], "nmap": ["nmap"],
    "metasploit": ["metasploit"], "fail2ban": ["fail2ban"], "nextjs": ["nextjs", "next.js"], "react": ["react"],
    "html/css": ["html/css", "html", "css"], "arduino": ["arduino"], "packet tracer": ["packet tracer"],
    "citrix": ["citrix"], "git": ["git", "github", "gitlab"],
    "ccna": ["ccna"], "ccnp": ["ccnp"], "comptia": ["comptia"], "mcsa": ["mcsa"], "az-900": ["az-900"],
    "az-104": ["az-104"], "lpic": ["lpic"], "iso 27001": ["iso 27001"], "secnumacademie": ["secnumacademie"],
}


# Même savoir-faire dit autrement : « assets » dans l'annonce, « parc informatique » dans le CV.
CONCEPTS = {
    "support utilisateur": ["support utilisateur", "support utilisateurs", "support aux utilisateurs", "digital bar", "helpdesk",
                            "service desk", "assistance et depannage", "assistance utilisateurs", "depannage des utilisateurs",
                            "support de proximite", "support informatique"],
    "tickets": ["ticket", "tickets", "ticketing", "incident", "incidents"],
    "parc": ["asset", "assets", "parc informatique", "gestion de parc", "inventaire du parc"],
    "postes": ["hardware", "poste de travail", "postes de travail", "poste client", "postes clients", "postes windows",
               "materiel informatique", "equipements informatiques"],
    "documentation": ["documentation technique", "redaction de documentation", "base de connaissances", "redaction de procedures"],
    "mobiles": ["flotte mobile", "iphone", "ipad", "smartphone", "smartphones", "mdm"],
    "salles": ["salle de reunion", "salles de reunion", "audiovisuel", "visioconference"],
}


def concepts(text: str) -> set[str]:
    n = norm(text)
    return {name for name, variants in CONCEPTS.items() if any(has(v, n) for v in variants)}


def has(term: str, normalized: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", normalized) is not None


def tech_terms(text: str) -> set[str]:
    n = norm(text)
    return {name for name, variants in TECH.items() if any(has(v, n) for v in variants)}


STOP = set("de du des le la les un une et en a au aux pour sur d l avec ou vers dans chez entre sans sous tout tous leur leurs".split())


def skill_known(skill: str, profile_text: str) -> bool:
    """Compétence demandée présente au profil : terme technique commun, sinon tous les mots utiles."""
    wanted, p = tech_terms(skill), norm(profile_text)
    if wanted:
        return wanted <= tech_terms(profile_text)
    same = concepts(skill)
    if same:
        return same <= concepts(profile_text)
    words = [w for w in re.findall(r"[a-z0-9+#]+", norm(skill)) if w not in STOP]
    return bool(words) and all(has(w, p) for w in words)


def facts_text(facts: list[dict]) -> str:
    return "\n".join(f"{f['label']} {f['detail']} {f['start']} {f['end']}"
                     + "".join(f" ; {a['term']}" for a in f.get("ajouts", [])) for f in facts)
