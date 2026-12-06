(function () {
  "use strict";

  // Confirmation avant les actions destructrices (formulaires avec data-confirm).
  document.addEventListener("submit", function (event) {
    var message = event.target.getAttribute("data-confirm");
    if (message && !window.confirm(message)) event.preventDefault();
  });

  // ---- Recherche et tri sur les pages collection / envies ----
  var grid = document.querySelector("[data-grid]");
  if (grid) {
    var search = document.querySelector("[data-search]");
    var sort = document.querySelector("[data-sort]");
    var noResult = document.querySelector("[data-noresult]");
    var cards = Array.prototype.slice.call(grid.children);
    var normalize = function (text) {
      return text.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
    };
    cards.forEach(function (card) { card._text = normalize(card.dataset.text || ""); });

    var filter = function () {
      var query = normalize(search.value.trim());
      var shown = 0;
      cards.forEach(function (card) {
        var match = !query || card._text.indexOf(query) !== -1;
        card.hidden = !match;
        if (match) shown++;
      });
      noResult.hidden = shown !== 0;
    };

    var reorder = function () {
      var sorted = cards.slice(); // ordre du serveur = par artiste
      if (sort.value === "recent") {
        sorted.sort(function (a, b) { return b.dataset.id - a.dataset.id; });
      } else if (sort.value === "year") {
        sorted.sort(function (a, b) { return (a.dataset.year || 9999) - (b.dataset.year || 9999); });
      }
      sorted.forEach(function (card) { grid.appendChild(card); });
    };

    search.addEventListener("input", filter);
    sort.addEventListener("change", reorder);
  }

  // ---- Formulaire d'ajout / modification ----
  var form = document.getElementById("vinyl-form");
  if (!form) return;

  var preview = form.querySelector("[data-cover-preview]");
  var fileInput = form.elements["cover_file"];
  var showPreview = function (src) {
    if (src) {
      preview.src = src;
      preview.hidden = false;
    }
  };

  fileInput.addEventListener("change", function () {
    if (fileInput.files.length) {
      form.elements["cover_url"].value = "";
      showPreview(URL.createObjectURL(fileInput.files[0]));
    }
  });

  var box = document.querySelector("[data-discogs]");
  var queryInput = box.querySelector("[data-discogs-q]");
  var goButton = box.querySelector("[data-discogs-go]");
  var message = box.querySelector("[data-discogs-msg]");
  var list = box.querySelector("[data-discogs-results]");

  var setField = function (name, value) {
    form.elements[name].value = value == null ? "" : value;
  };

  var pick = function (item, button) {
    setField("artist", item.artist);
    setField("title", item.title);
    setField("year", item.year);
    setField("label", item.label);
    setField("genre", item.genre);
    setField("cover_url", item.cover);
    fileInput.value = "";
    showPreview(item.cover || item.thumb);
    list.querySelectorAll(".result").forEach(function (el) { el.classList.remove("picked"); });
    button.classList.add("picked");
  };

  var render = function (results) {
    list.textContent = "";
    if (!results.length) {
      message.textContent = "Aucun résultat. Essaie avec le titre de l'album seul, ou le nom complet de l'artiste.";
      return;
    }
    message.textContent = "Clique sur un disque pour remplir le formulaire.";
    results.forEach(function (item) {
      var li = document.createElement("li");
      var button = document.createElement("button");
      button.type = "button";
      button.className = "result";
      if (item.thumb) {
        var img = document.createElement("img");
        img.src = item.thumb;
        img.alt = "";
        img.loading = "lazy";
        button.appendChild(img);
      }
      var text = document.createElement("span");
      var title = document.createElement("strong");
      title.textContent = item.title;
      var details = document.createElement("small");
      details.textContent = [item.artist, item.year, item.label].filter(Boolean).join(" · ");
      text.appendChild(title);
      text.appendChild(details);
      button.appendChild(text);
      button.addEventListener("click", function () { pick(item, button); });
      li.appendChild(button);
      list.appendChild(li);
    });
  };

  var run = function () {
    var query = queryInput.value.trim();
    if (!query) return;
    message.textContent = "Recherche en cours…";
    list.textContent = "";
    goButton.disabled = true;
    fetch(box.dataset.endpoint + "?q=" + encodeURIComponent(query), {
      headers: { Accept: "application/json" },
      credentials: "same-origin"
    })
      .then(function (response) {
        return response.json()
          .catch(function () { throw new Error("Réponse inattendue : es-tu toujours connecté ?"); })
          .then(function (data) {
            if (!response.ok) throw new Error(data.error || "Erreur " + response.status);
            return data;
          });
      })
      .then(function (data) { render(data.results); })
      .catch(function (error) { message.textContent = error.message; })
      .then(function () { goButton.disabled = false; });
  };

  goButton.addEventListener("click", run);
  queryInput.addEventListener("keydown", function (event) {
    if (event.key === "Enter") {
      event.preventDefault();
      run();
    }
  });
})();
