/*
 * Panier et suivi de commande côté client, en localStorage : il n'y a pas de
 * compte client (le cahier des charges ne prévoit aucune authentification
 * côté client), donc aucun état ne peut être stocké côté serveur entre deux
 * visites du navigateur. Une table = un token = un panier + un historique
 * de commandes, isolés les uns des autres.
 */

const Panier = {
  token() {
    return document.body.dataset.token;
  },

  cle() {
    return `menuklik:panier:${this.token()}`;
  },

  cleCommandes() {
    return `menuklik:commandes:${this.token()}`;
  },

  lire() {
    try {
      return JSON.parse(localStorage.getItem(this.cle())) || [];
    } catch (erreur) {
      return [];
    }
  },

  ecrire(lignes) {
    localStorage.setItem(this.cle(), JSON.stringify(lignes));
    this.mettreAJourBadge();
  },

  ajouter(produit, quantite) {
    const lignes = this.lire();
    const existante = lignes.find((l) => l.produit_id === produit.id);
    if (existante) {
      existante.quantite += quantite;
    } else {
      lignes.push({
        produit_id: produit.id,
        nom: produit.nom,
        prix: produit.prix,
        prix_original: produit.prix_original ?? produit.prix,
        image: produit.image || null,
        quantite: quantite,
      });
    }
    this.ecrire(lignes);
  },

  supprimer(produitId) {
    this.ecrire(this.lire().filter((l) => l.produit_id !== produitId));
  },

  modifierQuantite(produitId, quantite) {
    let lignes = this.lire();
    if (quantite <= 0) {
      lignes = lignes.filter((l) => l.produit_id !== produitId);
    } else {
      const ligne = lignes.find((l) => l.produit_id === produitId);
      if (ligne) ligne.quantite = quantite;
    }
    this.ecrire(lignes);
  },

  vider() {
    this.ecrire([]);
  },

  nombreArticles() {
    return this.lire().reduce((total, l) => total + l.quantite, 0);
  },

  total() {
    return this.lire().reduce((total, l) => total + l.quantite * l.prix, 0);
  },

  mettreAJourBadge() {
    const badge = document.getElementById("panier-badge");
    if (!badge) return;
    const nombre = this.nombreArticles();
    badge.textContent = nombre;
    badge.hidden = nombre === 0;
  },

  // --- Historique des commandes passées depuis cette table ---

  ajouterCommande(numeroCommande) {
    const commandes = this.listerCommandes();
    commandes.unshift(numeroCommande);
    localStorage.setItem(this.cleCommandes(), JSON.stringify(commandes.slice(0, 20)));
  },

  listerCommandes() {
    try {
      return JSON.parse(localStorage.getItem(this.cleCommandes())) || [];
    } catch (erreur) {
      return [];
    }
  },




    // --- Dernière commande (affichée sur la page de confirmation) ---

  cleDerniereCommande() {
    return `menuklik:derniere-commande:${this.token()}`;
  },

  enregistrerDerniereCommande(infos) {
    localStorage.setItem(this.cleDerniereCommande(), JSON.stringify(infos));
  },

  lireDerniereCommande() {
    try {
      return JSON.parse(localStorage.getItem(this.cleDerniereCommande()));
    } catch (erreur) {
      return null;
    }
  },
};

function formaterPrix(montant) {
  return `${Number(montant).toLocaleString("fr-FR")} FCFA`;
}

function getCookie(nom) {
  const match = document.cookie.match("(^|;)\\s*" + nom + "\\s*=\\s*([^;]+)");
  return match ? match.pop() : "";
}

document.addEventListener("DOMContentLoaded", () => Panier.mettreAJourBadge());



document.addEventListener("DOMContentLoaded", () => Panier.mettreAJourBadge());

// Mise à jour aussi quand la page est restaurée via le bouton retour
window.addEventListener("pageshow", () => Panier.mettreAJourBadge());