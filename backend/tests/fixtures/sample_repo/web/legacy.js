const { App } = require("./App");

function render(target) {
  target.innerHTML = App();
}

module.exports = { render };
