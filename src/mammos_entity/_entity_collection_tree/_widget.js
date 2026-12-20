let nextRequestId = 0;

function findLazyNode(root, lazyId) {
  if (root.dataset.lazyId === lazyId) {
    return root;
  }
  return Array.from(root.querySelectorAll("[data-lazy-id]")).find(
    (element) => element.dataset.lazyId === lazyId,
  ) ?? null;
}

function childrenContainer(node) {
  return node.children[1] ?? null;
}

function footerContainer(node) {
  return node.children[2] ?? null;
}

function eventTargetElement(target) {
  return target instanceof HTMLElement ? target : target?.parentElement ?? null;
}

function htmlFragment(htmlText) {
  const template = document.createElement("template");
  template.innerHTML = htmlText ?? "";
  return template.content;
}

function requestLazyNode(model, root, lazyId, { force = false, loadAll = false } = {}) {
  const node = findLazyNode(root, lazyId);
  if (!node || (node instanceof HTMLDetailsElement && !node.open)) {
    return;
  }
  if (!force && node.dataset.lazyLoaded === "true") {
    return;
  }
  if (node.dataset.lazyLoading === "true" || node.dataset.lazyDone === "true") {
    return;
  }
  const requestId = ++nextRequestId;
  node.dataset.lazyRequestId = String(requestId);
  node.dataset.lazyLoading = "true";
  model.send({
    kind: "render-lazy",
    lazy_id: lazyId,
    request_id: requestId,
    load_all: loadAll,
  });
}

function invalidateLazyRequest(node) {
  delete node.dataset.lazyRequestId;
  node.dataset.lazyLoading = "false";
}

function resetCollectionNode(node) {
  const container = childrenContainer(node);
  if (container) {
    container.innerHTML = node.dataset.initialChildrenHtml ?? "";
  }
  const footer = footerContainer(node);
  if (footer) {
    footer.innerHTML = "";
  }
  node.dataset.hasControls = "false";
  node.dataset.lazyDone = "false";
  node.dataset.lazyLoaded = "false";
  invalidateLazyRequest(node);
}

function responseMatchesRequest(node, message) {
  return node.dataset.lazyRequestId === String(message.request_id);
}

function appendChildren(node, htmlText) {
  if (!htmlText) {
    return;
  }
  const container = childrenContainer(node);
  if (container) {
    container.append(htmlFragment(htmlText));
  }
}

function replaceControls(node, htmlText) {
  const footer = footerContainer(node);
  if (!footer) {
    return;
  }
  footer.innerHTML = htmlText ?? "";
  node.dataset.hasControls = htmlText ? "true" : "false";
}

function installRoot(model, el) {
  el.innerHTML = model.get("root_html");
  const root = el.querySelector(".mammos-entity-collection");
  if (!root) {
    return null;
  }
  requestLazyNode(model, root, root.dataset.lazyId, { force: true });
  return root;
}

function render({ model, el }) {
  let root = installRoot(model, el);

  const handleCollectionControl = (event) => {
    const button = eventTargetElement(event.target)?.closest(".collection-control");
    if (!(button instanceof HTMLElement) || !root) {
      return;
    }
    event.preventDefault();
    if (button.dataset.lazyTargetId) {
      requestLazyNode(model, root, button.dataset.lazyTargetId, {
        force: true,
        loadAll: button.dataset.lazyAction === "all",
      });
    }
  };

  const handleToggle = (event) => {
    const target = event.target;
    if (!(target instanceof HTMLDetailsElement)) {
      return;
    }
    if (!target.dataset.lazyId) {
      return;
    }
    if (!target.open) {
      if (target.dataset.lazyPatch === "append-children") {
        resetCollectionNode(target);
        model.send({
          kind: "release-lazy",
          lazy_id: target.dataset.lazyId,
        });
      } else {
        invalidateLazyRequest(target);
      }
      return;
    }
    if (root) {
      requestLazyNode(model, root, target.dataset.lazyId);
    }
  };

  const handleMessage = (message) => {
    if (!root || typeof message !== "object" || message === null) {
      return;
    }
    if (message.kind === "lazy-rendered") {
      const node = findLazyNode(root, message.lazy_id);
      if (!node || !responseMatchesRequest(node, message)) {
        return;
      }
      delete node.dataset.lazyRequestId;
      if (message.patch === "replace-self") {
        const replacement = htmlFragment(message.html).firstElementChild;
        if (replacement) {
          node.replaceWith(replacement);
        }
        return;
      }
      appendChildren(node, message.html);
      replaceControls(node, message.controls_html);
      node.dataset.lazyLoading = "false";
      node.dataset.lazyDone = message.done ? "true" : "false";
      node.dataset.lazyLoaded = "true";
      return;
    }
    if (message.kind === "lazy-error") {
      const node = findLazyNode(root, message.lazy_id);
      if (!node || !responseMatchesRequest(node, message)) {
        return;
      }
      delete node.dataset.lazyRequestId;
      node.dataset.lazyLoading = "false";
      console.error(message.message || "Unable to render lazy node.");
    }
  };

  const rerender = () => {
    root = installRoot(model, el);
  };

  el.addEventListener("toggle", handleToggle, true);
  el.addEventListener("click", handleCollectionControl);
  model.on("msg:custom", handleMessage);
  model.on("change:root_html", rerender);

  return () => {
    el.removeEventListener("toggle", handleToggle, true);
    el.removeEventListener("click", handleCollectionControl);
    model.off("msg:custom", handleMessage);
    model.off("change:root_html", rerender);
  };
}

export default { render };
