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
    // Ordre du serveur : par artiste (collection) ou par priorité (envies).
    var baseOrder = Array.prototype.slice.call(grid.children);
    var normalize = function (text) {
      return text.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
    };
    baseOrder.forEach(function (card) { card._text = normalize(card.dataset.text || ""); });

    var reorderUrl = grid.dataset.reorder;
    var canDrag = function () {
      return Boolean(reorderUrl) && sort.value === "default" && !search.value.trim();
    };
    var updateDragState = function () { grid.classList.toggle("can-drag", canDrag()); };

    var filter = function () {
      var query = normalize(search.value.trim());
      var shown = 0;
      baseOrder.forEach(function (card) {
        var match = !query || card._text.indexOf(query) !== -1;
        card.hidden = !match;
        if (match) shown++;
      });
      noResult.hidden = shown !== 0;
      updateDragState();
    };

    var reorder = function () {
      var sorted = baseOrder.slice();
      if (sort.value === "recent") {
        sorted.sort(function (a, b) { return b.dataset.id - a.dataset.id; });
      } else if (sort.value === "year") {
        sorted.sort(function (a, b) { return (a.dataset.year || 9999) - (b.dataset.year || 9999); });
      } else if (sort.value === "artist") {
        sorted.sort(function (a, b) {
          return a.dataset.artist.localeCompare(b.dataset.artist, "fr", { sensitivity: "base" });
        });
      }
      sorted.forEach(function (card) { grid.appendChild(card); });
      updateDragState();
    };

    search.addEventListener("input", filter);
    sort.addEventListener("change", reorder);
    updateDragState();

    // ---- Classement de la liste d'envies par glisser-déposer (propriétaire) ----
    if (reorderUrl) {
      var statusLine = document.querySelector("[data-order-status]");
      var token = document.querySelector('meta[name="csrf-token"]').content;
      var setStatus = function (text) { if (statusLine) statusLine.textContent = text; };

      var renumber = function () {
        baseOrder.forEach(function (card, index) {
          var rank = card.querySelector("[data-rank]");
          if (rank) rank.textContent = index + 1;
        });
      };

      var save = function () {
        baseOrder = Array.prototype.slice.call(grid.children);
        renumber();
        setStatus("Enregistrement…");
        fetch(reorderUrl, {
          method: "POST",
          credentials: "same-origin",
          headers: { "Content-Type": "application/json", "X-CSRFToken": token },
          body: JSON.stringify({ ids: baseOrder.map(function (card) { return Number(card.dataset.id); }) })
        })
          .then(function (response) {
            return response.json().catch(function () { return {}; }).then(function (data) {
              if (!response.ok) throw new Error(data.error || "erreur " + response.status);
            });
          })
          .then(function () { setStatus("Ordre enregistré ✓"); })
          .catch(function (error) { setStatus("Ordre non enregistré : " + error.message); });
      };

      var dragging = null;
      var moved = false;

      grid.addEventListener("pointerdown", function (event) {
        var handle = event.target.closest(".drag-handle");
        if (!handle || !canDrag()) return;
        event.preventDefault();
        dragging = handle.closest(".card");
        moved = false;
        dragging.classList.add("dragging");
        handle.setPointerCapture(event.pointerId);
      });

      grid.addEventListener("pointermove", function (event) {
        if (!dragging) return;
        // Défilement automatique près des bords (utile sur téléphone).
        if (event.clientY < 60) window.scrollBy(0, -14);
        else if (event.clientY > window.innerHeight - 60) window.scrollBy(0, 14);
        var under = document.elementFromPoint(event.clientX, event.clientY);
        var target = under && under.closest(".card");
        if (!target || target === dragging || target.parentNode !== grid) return;
        var box = target.getBoundingClientRect();
        var before = event.clientY < box.top ? true
          : event.clientY > box.bottom ? false
          : event.clientX < box.left + box.width / 2;
        var reference = before ? target : target.nextSibling;
        if (reference !== dragging && reference !== dragging.nextSibling) {
          grid.insertBefore(dragging, reference);
          moved = true;
        }
      });

      var endDrag = function () {
        if (!dragging) return;
        dragging.classList.remove("dragging");
        dragging = null;
        if (moved) save();
      };
      grid.addEventListener("pointerup", endDrag);
      grid.addEventListener("pointercancel", endDrag);

      // Au clavier : flèches sur la poignée.
      grid.addEventListener("keydown", function (event) {
        var handle = event.target.closest(".drag-handle");
        if (!handle || !canDrag()) return;
        var card = handle.closest(".card");
        if ((event.key === "ArrowLeft" || event.key === "ArrowUp") && card.previousElementSibling) {
          grid.insertBefore(card, card.previousElementSibling);
        } else if ((event.key === "ArrowRight" || event.key === "ArrowDown") && card.nextElementSibling) {
          grid.insertBefore(card.nextElementSibling, card);
        } else {
          return;
        }
        event.preventDefault();
        handle.focus();
        save();
      });
    }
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
