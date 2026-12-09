// Recreate the SynapseOS dock. Used by synapseos-apply-dock.
(function () {
    var existing = panels();
    for (var i = existing.length - 1; i >= 0; --i) {
        existing[i].remove();
    }

    var panel = new Panel;
    panel.location = "bottom";
    panel.height = 46;
    panel.hiding = "none";
    panel.alignment = "center";
    panel.floating = false;
    panel.opacity = "opaque";
    panel.lengthMode = "fit";

    var clock = panel.addWidget("org.kde.plasma.digitalclock");
    clock.currentConfigGroup = ["Appearance"];
    clock.writeConfig("showSeconds", 0);
    clock.writeConfig("showDate", false);
    clock.writeConfig("use24hFormat", 0);
    clock.writeConfig("autoFontAndSize", false);
    clock.writeConfig("fontFamily", "JetBrainsMono Nerd Font");
    clock.writeConfig("fontSize", 12);
    clock.writeConfig("fontWeight", 50);

    try { panel.addWidget("org.kde.plasma.weather"); } catch (error) {}

    var kickoff = panel.addWidget("org.kde.plasma.kickoff");
    kickoff.currentConfigGroup = ["General"];
    kickoff.writeConfig("icon", "synapseos-launcher");

    var tasks = panel.addWidget("org.kde.plasma.icontasks");
    tasks.currentConfigGroup = ["General"];
    var launchers = [
        "org.kde.dolphin.desktop",
        "firefox.desktop",
        "org.kde.kate.desktop",
        "kitty.desktop",
        "synapseos-assistant.desktop",
        "aether.desktop",
        "systemsettings.desktop"
    ].filter(function (desktopFile) {
        return applicationExists(desktopFile);
    }).map(function (desktopFile) {
        return "applications:" + desktopFile;
    });
    tasks.writeConfig("launchers", launchers.join(","));
    tasks.writeConfig("fill", false);
    tasks.writeConfig("maxStripes", 1);
    tasks.writeConfig("forceStripes", false);
    tasks.writeConfig("groupingStrategy", 0);
    tasks.writeConfig("iconSpacing", 0);
    tasks.writeConfig("showOnlyCurrentDesktop", true);
    tasks.writeConfig("launchInPlace", true);
})();
