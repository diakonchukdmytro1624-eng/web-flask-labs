const name = JSON.parse(document.querySelector("#name-data").textContent);
console.info(name);
document.querySelector("#name-out").textContent = name;
