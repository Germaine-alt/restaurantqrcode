"""
Statistiques globales de la plateforme (Super Administrateur, section 3.3).
La page suit une période choisie (?debut=AAAA-MM-JJ&fin=AAAA-MM-JJ).
"""
import unicodedata
from datetime import date, timedelta

from django.db.models import Avg, Count, DecimalField, ExpressionWrapper, F, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone
from django.views.generic import TemplateView

from backend.models import Commande, Paiement, Restaurant, RestaurantUtilisateur

from .mixins import SuperAdminRequiredMixin

# Coordonnées (lat, lng) de secours quand un restaurant n'a pas de position GPS
COORDS_VILLES = {
    "lome": (6.1725, 1.2314), "kpalime": (6.9000, 0.6333), "sokode": (8.9833, 1.1333),
    "tsevie": (6.4258, 1.2133), "kara": (9.5511, 1.1861), "atakpame": (7.5333, 1.1333),
    "aneho": (6.2333, 1.6000), "dapaong": (10.8625, 0.2067), "mango": (10.3500, 0.4667),
    "sansanne-mango": (10.3500, 0.4667), "bassar": (9.2500, 0.7833), "tchamba": (9.0333, 1.4167),
    "badou": (7.5833, 0.6000), "notse": (6.9500, 1.1667), "vogan": (6.3333, 1.5333),
    "kande": (9.9500, 1.0333), "blitta": (8.3167, 0.9833), "tabligbo": (6.5833, 1.5000),
}

CHAMP_DATE = "date_commande"          # date de la commande
CHAMP_PAIEMENT = "mode_paiement"      # MOBILE_MONEY / TABLE
LIBELLES_PAIEMENT = {
    "MOBILE_MONEY": "Mobile Money",
    "TABLE": "Paiement à table",
    "CARTE": "Carte bancaire",
    "AUTRE": "Autre",
}

# montant_total est une @property : en base, on somme quantite x prix_unitaire
MONTANT_LIGNES = ExpressionWrapper(
    F("lignes__quantite") * F("lignes__prix_unitaire"),
    output_field=DecimalField(max_digits=14, decimal_places=0),
)

MOIS_COURTS = ["janv.", "févr.", "mars", "avr.", "mai", "juin",
               "juil.", "août", "sept.", "oct.", "nov.", "déc."]

PERIODE_MAX_JOURS = 365


def _cle(nom):
    """« Lomé » -> « lome » (sans accents, minuscule) pour chercher dans COORDS_VILLES."""
    sans_accents = unicodedata.normalize("NFD", nom or "").encode("ascii", "ignore").decode()
    return sans_accents.strip().lower()


def _fmt_date(d):
    return f"{d.day} {MOIS_COURTS[d.month - 1]}"


def _fmt_long(d):
    """« 01 sept. 2025 » comme sur la maquette."""
    return f"{d.day:02d} {MOIS_COURTS[d.month - 1]} {d.year}"


def _tendance(actuel, precedent):
    """Évolution en % ; None si on ne peut pas comparer."""
    if not precedent:
        return None
    return round((actuel - precedent) / precedent * 100)


def _dans(qs, champ, debut, fin):
    """Filtre sur les jours [debut, fin] inclus (objets date)."""
    return qs.filter(**{f"{champ}__date__gte": debut, f"{champ}__date__lte": fin})


def _montant(qs):
    return qs.aggregate(t=Sum(MONTANT_LIGNES))["t"] or 0


def _serie(qs, champ, debut, fin, montant=False):
    """Valeurs jour par jour entre debut et fin (une seule requête)."""
    base = _dans(qs, champ, debut, fin).annotate(jour=TruncDate(champ)).order_by().values("jour")
    if montant:
        lignes = base.annotate(v=Sum(MONTANT_LIGNES))
    else:
        lignes = base.annotate(v=Count("id"))
    par_jour = {l["jour"]: (l["v"] or 0) for l in lignes}

    labels, valeurs = [], []
    jour = debut
    while jour <= fin:
        labels.append(_fmt_date(jour))
        v = par_jour.get(jour, 0)
        valeurs.append(float(v) if montant else int(v))
        jour += timedelta(days=1)
    return labels, valeurs


def _lire_periode(get, aujourdhui):
    """Lit ?debut=&fin= ; par défaut : du 1er du mois à aujourd'hui."""
    def _d(valeur):
        try:
            return date.fromisoformat(valeur)
        except (TypeError, ValueError):
            return None

    debut, fin = _d(get.get("debut")), _d(get.get("fin"))
    if not debut or not fin:
        return aujourdhui.replace(day=1), aujourdhui
    if debut > fin:
        debut, fin = fin, debut
    fin = min(fin, aujourdhui)
    debut = min(debut, fin)
    if (fin - debut).days > PERIODE_MAX_JOURS:
        debut = fin - timedelta(days=PERIODE_MAX_JOURS)
    return debut, fin


def _raccourcis(aujourdhui, debut, fin):
    debut_mois = aujourdhui.replace(day=1)
    fin_mois_prec = debut_mois - timedelta(days=1)
    choix = [
        ("7 derniers jours", aujourdhui - timedelta(days=6), aujourdhui),
        ("30 derniers jours", aujourdhui - timedelta(days=29), aujourdhui),
        ("Ce mois-ci", debut_mois, aujourdhui),
        ("Mois précédent", fin_mois_prec.replace(day=1), fin_mois_prec),
        ("Cette année", aujourdhui.replace(month=1, day=1), aujourdhui),
    ]
    return [
        {"label": l, "debut": d.isoformat(), "fin": f.isoformat(), "actif": (d, f) == (debut, fin)}
        for l, d, f in choix
    ]


def _dans_togo(lat, lng):
        """Rejette un GPS absent ou hors du Togo (erreur de saisie, valeur par défaut...)."""
        return (lat is not None and lng is not None
                and 6.0 <= float(lat) <= 11.2 and -0.2 <= float(lng) <= 1.9)


class StatistiqueView(SuperAdminRequiredMixin, TemplateView):
    template_name = "front_super_admin/statistic.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        aujourdhui = timezone.localdate()
        debut, fin = _lire_periode(self.request.GET, aujourdhui)

        # Période précédente de même durée (pour les tendances)
        nb_jours = (fin - debut).days + 1
        prec_fin = debut - timedelta(days=1)
        prec_debut = prec_fin - timedelta(days=nb_jours - 1)

        restaurants = Restaurant.objects.all()
        admins = RestaurantUtilisateur.objects.filter(est_principal=True)
        commandes_all = Commande.objects.exclude(statut=Commande.Statut.ANNULEE)
        commandes = _dans(commandes_all, CHAMP_DATE, debut, fin)          # commandes de la période
        commandes_prec = _dans(commandes_all, CHAMP_DATE, prec_debut, prec_fin)

        # --- Croissance : période vs période précédente ---
        resto_periode = _dans(restaurants, "date_creation", debut, fin).count()
        resto_prec = _dans(restaurants, "date_creation", prec_debut, prec_fin).count()
        admin_periode = _dans(admins, "utilisateur__date_joined", debut, fin).count()
        admin_prec = _dans(admins, "utilisateur__date_joined", prec_debut, prec_fin).count()

        total_commandes = commandes.count()
        cmd_prec = commandes_prec.count()
        montant_total = _montant(commandes)
        ca_prec = _montant(commandes_prec)

        # Restaurants et admins : total cumulé à la fin de la période
        total_restaurants = restaurants.filter(date_creation__date__lte=fin).count()
        total_admins = admins.filter(utilisateur__date_joined__date__lte=fin).count()

        # --- Séries jour par jour (cartes + graphique d'évolution) ---
        labels, serie_cmd = _serie(commandes_all, CHAMP_DATE, debut, fin)
        _, serie_ca = _serie(commandes_all, CHAMP_DATE, debut, fin, montant=True)
        _, serie_resto = _serie(restaurants, "date_creation", debut, fin)
        _, serie_admin = _serie(admins, "utilisateur__date_joined", debut, fin)

        context["cartes"] = [
            {"icone": "resto", "couleur": "green", "hex": "#1FA971", "label": "Restaurants inscrits",
             "valeur": total_restaurants, "tendance": _tendance(resto_periode, resto_prec), "serie": serie_resto},
            {"icone": "users", "couleur": "blue", "hex": "#3B82F6", "label": "Utilisateurs administrateurs",
             "valeur": total_admins, "tendance": _tendance(admin_periode, admin_prec), "serie": serie_admin},
            {"icone": "bag", "couleur": "purple", "hex": "#8B5CF6", "label": "Commandes totales",
             "valeur": total_commandes, "tendance": _tendance(total_commandes, cmd_prec), "serie": serie_cmd},
            {"icone": "coin", "couleur": "orange", "hex": "#F5A524", "label": "Montant des commandes",
             "valeur": montant_total, "suffixe": "F", "tendance": _tendance(montant_total, ca_prec), "serie": serie_ca},
        ]

        context["evolution"] = {
            "labels": labels,
            "commandes": serie_cmd,
            "montants": [round(m / 1000, 1) for m in serie_ca],   # en milliers de F
        }

        # --- Répartition des paiements (commandes de la période) ---
        couleurs = ["#3B82F6", "#1FA971", "#8B5CF6", "#FB923C", "#94A3B8"]
        brut = list(commandes.order_by().values(CHAMP_PAIEMENT).annotate(n=Count("id")).order_by("-n"))
        total_p = sum(l["n"] for l in brut) or 1
        paiements = []
        for i, ligne in enumerate(brut):
            cle = ligne[CHAMP_PAIEMENT]
            paiements.append({
                "label": LIBELLES_PAIEMENT.get(cle, (cle or "Autre").replace("_", " ").capitalize()),
                "valeur": ligne["n"],
                "pourcent": round(ligne["n"] / total_p * 100),
                "couleur": couleurs[i % len(couleurs)],
            })
        context["paiements"] = paiements
        context["paiements_json"] = {
            "labels": [p["label"] for p in paiements],
            "valeurs": [p["valeur"] for p in paiements],
            "couleurs": [p["couleur"] for p in paiements],
        }
        context["total_commandes"] = total_commandes

        # --- Top 5 restaurants (sur la période) ---
        top = list(commandes.order_by().values("restaurant__nom").annotate(n=Count("id")).order_by("-n")[:5])
        max_top = max((t["n"] for t in top), default=1) or 1
        palette = ["#2563EB", "#16A34A", "#FB923C", "#8B5CF6", "#2DD4BF"]
        context["top_restaurants"] = [
            {"rang": i + 1, "nom": t["restaurant__nom"], "valeur": t["n"],
             "pourcent": round(t["n"] / (total_commandes or 1) * 100),
             "barre": round(t["n"] / max_top * 100),
             "couleur": palette[i % len(palette)]}
            for i, t in enumerate(top)
        ]

        # --- Commandes par ville (top 4 + Autres) + points de la carte ---
        # --- Commandes par ville (toutes les villes avec un restaurant, même sans commande) ---
        cmd_par_ville = {
            (v["restaurant__ville"] or "Non renseigné"): v["n"]
            for v in commandes.order_by().values("restaurant__ville").annotate(n=Count("id"))
        }
        restos_par_ville = (
            restaurants.order_by().values("ville")
            .annotate(lat=Avg("latitude"), lng=Avg("longitude"))
        )

        villes = []
        for r in restos_par_ville:
            nom = r["ville"] or "Non renseigné"
            villes.append({"nom": nom, "n": cmd_par_ville.get(nom, 0),
                        "lat": r["lat"], "lng": r["lng"]})
        villes.sort(key=lambda v: -v["n"])

        # Barres : top 4 + Autres
        principales = [(v["nom"], v["n"]) for v in villes[:4]]
        reste = sum(v["n"] for v in villes[4:])
        if reste:
            principales.append(("Autres", reste))
        total_v = sum(n for _, n in principales) or 1
        max_v = max((n for _, n in principales), default=1) or 1
        context["villes"] = [
            {"nom": nom, "pourcent": round(n / total_v * 100), "barre": round(n / max_v * 100)}
            for nom, n in principales
        ]




        

        # Points de la carte : GPS du restaurant en priorité, sinon coordonnées de la ville
        total_carte = sum(v["n"] for v in villes) or 1
        points = []
        for v in villes:
            lat, lng = v["lat"], v["lng"]
            if not _dans_togo(lat, lng):
                lat, lng = COORDS_VILLES.get(_cle(v["nom"]), (None, None))
            if lat is None or lng is None:
                continue
            points.append({"nom": v["nom"], "n": v["n"],
                        "pourcent": round(v["n"] / total_carte * 100),
                        "lat": float(lat), "lng": float(lng)})
        context["carte_points"] = points




        # --- Activité récente (indépendante de la période : les derniers événements) ---
        evenements = []
        r = restaurants.order_by("-date_creation").first()
        if r:
            evenements.append({"type": "resto", "titre": "Nouveau restaurant inscrit",
                               "detail": r.nom, "date": r.date_creation})
        c = commandes_all.select_related("restaurant").order_by(f"-{CHAMP_DATE}").first()
        if c:
            evenements.append({"type": "commande", "titre": "Nouvelle commande",
                               "detail": f"#{c.numero_commande} – {c.restaurant.nom}",
                               "date": getattr(c, CHAMP_DATE)})
        p = (Paiement.objects.filter(statut=Paiement.Statut.REUSSI, date_paiement__isnull=False)
             .select_related("commande").order_by("-date_paiement").first())
        if p:
            origine = (LIBELLES_PAIEMENT.get(p.commande.mode_paiement, "Commande")
                       if p.commande_id else "Abonnement")
            evenements.append({"type": "paiement", "titre": "Paiement reçu",
                               "detail": f"{int(p.montant):,} F – {origine}".replace(",", " "),
                               "date": p.date_paiement})
        a = admins.select_related("utilisateur", "restaurant").order_by("-utilisateur__date_joined").first()
        if a:
            evenements.append({"type": "admin", "titre": "Nouveau compte admin",
                               "detail": f"{a.utilisateur.username} – {a.restaurant.nom}",
                               "date": a.utilisateur.date_joined})
        evenements.sort(key=lambda e: e["date"], reverse=True)
        context["activites"] = evenements[:4]

        # --- Performances de la période ---
        context["performances"] = [
            {"couleur": "green", "valeur": _tendance(total_commandes, cmd_prec),
             "label": "Commandes globales", "sub": "par rapport à la période précédente"},
            {"couleur": "blue", "valeur": _tendance(montant_total, ca_prec),
             "label": "Chiffre d'affaires", "sub": "par rapport à la période précédente"},
            {"couleur": "teal", "valeur": _tendance(resto_periode, resto_prec),
             "label": "Nouveaux restaurants", "sub": "inscrits sur la période"},
            {"couleur": "orange", "valeur": _tendance(admin_periode, admin_prec),
             "label": "Nouveaux utilisateurs admin", "sub": "par rapport à la période précédente"},
        ]

        # --- Sélecteur de période ---
        context["periode_debut"] = _fmt_long(debut)
        context["periode_fin"] = _fmt_long(fin)
        context["debut_iso"] = debut.isoformat()
        context["fin_iso"] = fin.isoformat()
        context["aujourdhui_iso"] = aujourdhui.isoformat()
        context["raccourcis"] = _raccourcis(aujourdhui, debut, fin)
        return context