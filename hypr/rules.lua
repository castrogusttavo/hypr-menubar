-- Add to your Hyprland config.

hl.on("hyprland.start", function ()
    hl.exec_cmd("python3 ~/.config/waybar/wallcolor.py; exec waybar")
    hl.exec_cmd("swaync")
end)

-- blur behind the menus
hl.layer_rule({
    name  = "blur-waybar-popup",
    match = { namespace = "^waybar-popup$" },

    blur         = true,
    ignore_alpha = 0.2,
})

-- the island's panel animates itself
hl.layer_rule({
    name    = "island-panel",
    match   = { namespace = "^waybar-island-panel$" },
    no_anim = true,
    blur    = false,
})
