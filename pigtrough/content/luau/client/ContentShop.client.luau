-- Simple generated shop UI: lists purchasable skins/cosmetics from
-- ContentCatalog and fires PurchaseContent. Restyle freely; the catalog
-- and server validation are the contract.

local Players = game:GetService("Players")
local ReplicatedStorage = game:GetService("ReplicatedStorage")

local PigTrough = ReplicatedStorage:WaitForChild("PigTrough")
local Catalog = require(PigTrough:WaitForChild("ContentCatalog"))
local remote = PigTrough:WaitForChild("PurchaseContent")

local gui = Instance.new("ScreenGui")
gui.Name = "ContentShop"
gui.Parent = Players.LocalPlayer:WaitForChild("PlayerGui")

local frame = Instance.new("ScrollingFrame")
frame.Size = UDim2.new(0, 260, 0, 360)
frame.Position = UDim2.new(1, -276, 0.5, -180)
frame.CanvasSize = UDim2.new(0, 0, 0, 0)
frame.AutomaticCanvasSize = Enum.AutomaticSize.Y
frame.BackgroundTransparency = 0.25
frame.Parent = gui

local layout = Instance.new("UIListLayout")
layout.Padding = UDim.new(0, 4)
layout.Parent = frame

local title = Instance.new("TextLabel")
title.Size = UDim2.new(1, 0, 0, 32)
title.Text = Catalog.topic .. " Shop"
title.Font = Enum.Font.GothamBold
title.TextSize = 18
title.BackgroundTransparency = 1
title.Parent = frame

local function addItem(item)
	local button = Instance.new("TextButton")
	button.Size = UDim2.new(1, -8, 0, 40)
	button.Text = string.format("%s (%s) - %d Coins", item.name, item.rarity, item.priceCoins)
	button.Font = Enum.Font.Gotham
	button.TextSize = 14
	button.TextWrapped = true
	button.Parent = frame
	button.Activated:Connect(function()
		remote:FireServer(item.id)
	end)
end

for _, item in ipairs(Catalog.skins) do
	addItem(item)
end
for _, item in ipairs(Catalog.cosmetics) do
	addItem(item)
end
