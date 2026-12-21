-- Generated content shop: validates purchases against ContentCatalog and
-- grants/applies skins and cosmetics. Prices are in in-game Coins
-- (leaderstats.Coins when present); no real-money products are created here.

local Players = game:GetService("Players")
local ReplicatedStorage = game:GetService("ReplicatedStorage")

local PigTrough = ReplicatedStorage:WaitForChild("PigTrough")
local Catalog = require(PigTrough:WaitForChild("ContentCatalog"))

local itemsById = {}
for _, section in ipairs({ Catalog.skins, Catalog.cosmetics, Catalog.mapElements }) do
	for _, item in ipairs(section) do
		itemsById[item.id] = item
	end
end

local remote = Instance.new("RemoteEvent")
remote.Name = "PurchaseContent"
remote.Parent = PigTrough

local function inventory(player)
	local folder = player:FindFirstChild("ContentInventory")
	if not folder then
		folder = Instance.new("Folder")
		folder.Name = "ContentInventory"
		folder.Parent = player
	end
	return folder
end

local function hexToColor3(hex)
	local r = tonumber(string.sub(hex, 2, 3), 16) / 255
	local g = tonumber(string.sub(hex, 4, 5), 16) / 255
	local b = tonumber(string.sub(hex, 6, 7), 16) / 255
	return Color3.new(r, g, b)
end

local function applySkin(player, item)
	local character = player.Character
	if not character then
		return
	end
	local primary = hexToColor3(item.colors.primary)
	local accent = hexToColor3(item.colors.accent)
	for _, part in ipairs(character:GetDescendants()) do
		if part:IsA("BasePart") and part.Name ~= "HumanoidRootPart" then
			part.Color = if part.Name == "Head" then accent else primary
			part.Material = Enum.Material[item.material] or Enum.Material.SmoothPlastic
		end
	end
end

local function applyCosmetic(player, item)
	local character = player.Character
	local root = character and character:FindFirstChild("HumanoidRootPart")
	if not root then
		return
	end
	local existing = character:FindFirstChild("PigTroughCosmetic")
	if existing then
		existing:Destroy()
	end
	local part = Instance.new("Part")
	part.Name = "PigTroughCosmetic"
	part.Size = Vector3.new(item.geometry.size[1], item.geometry.size[2], item.geometry.size[3])
	part.Color = hexToColor3(item.colors.primary)
	part.Material = Enum.Material[item.material] or Enum.Material.SmoothPlastic
	part.CanCollide = false
	part.Massless = true
	part.CFrame = root.CFrame * CFrame.new(0, 2.2, 0)
	part.Parent = character
	local weld = Instance.new("WeldConstraint")
	weld.Part0 = root
	weld.Part1 = part
	weld.Parent = part
end

remote.OnServerEvent:Connect(function(player, itemId)
	local item = itemsById[itemId]
	if not item or not item.purchasable then
		return
	end
	local owned = inventory(player)
	if owned:FindFirstChild(item.id) then
		-- Already owned: re-apply for free.
		if item.kind == "skin" then
			applySkin(player, item)
		elseif item.kind == "cosmetic" then
			applyCosmetic(player, item)
		end
		return
	end
	local leaderstats = player:FindFirstChild("leaderstats")
	local coins = leaderstats and leaderstats:FindFirstChild("Coins")
	if coins and coins.Value < item.priceCoins then
		return
	end
	if coins then
		coins.Value -= item.priceCoins
	end
	local record = Instance.new("BoolValue")
	record.Name = item.id
	record.Value = true
	record.Parent = owned
	if item.kind == "skin" then
		applySkin(player, item)
	elseif item.kind == "cosmetic" then
		applyCosmetic(player, item)
	end
end)

Players.PlayerAdded:Connect(inventory)
