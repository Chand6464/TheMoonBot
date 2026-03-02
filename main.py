import discord
from discord import app_commands
from discord.ext import commands, tasks
import chat_exporter
import os
import json
import asyncio
import io
import datetime
from dotenv import load_dotenv

load_dotenv()

# --- INITIALIZATION ---
class MyBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.guilds = True
        intents.messages = True
        intents.message_content = True
        intents.members = True 
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self):
        # Register command groups
        self.tree.add_command(ticket_group)
        self.tree.add_command(prefixtag_group)
        
        # Global Sync to make all commands (including standalone ones) appear
        synced = await self.tree.sync()
        print(f"✅ Synced {len(synced)} commands globally.")
        
        # Start the nickname monitor
        self.check_tags_loop.start()

    @tasks.loop(seconds=30)
    async def check_tags_loop(self):
        if not os.path.exists('tags.json'):
            return
        
        try:
            with open('tags.json', 'r') as f:
                content = f.read().strip()
                tags = json.loads(content) if content else {}
        except:
            return

        for guild in self.guilds:
            guild_id = str(guild.id)
            if guild_id not in tags:
                continue
            
            guild_tags = tags[guild_id]
            for member in guild.members:
                if member.bot or member.id == guild.owner_id:
                    continue
                
                found_prefix = None
                for role_id, prefix in guild_tags.items():
                    role = guild.get_role(int(role_id))
                    if role and role in member.roles:
                        found_prefix = prefix
                        break

                # Get their name without any existing prefix
                raw_name = member.global_name or member.name
                
                if found_prefix:
                    # Specific Format: Prefix | Name
                    target_nick = f"{found_prefix} {raw_name}"
                    if member.display_name != target_nick:
                        try:
                            await member.edit(nick=target_nick[:32])
                        except discord.Forbidden:
                            pass 
                else:
                    # Reset nickname if they no longer have a tag role
                    if " " in member.display_name:
                        try:
                            await member.edit(nick=None)
                        except:
                            pass

client = MyBot()

# --- TRANSCRIPT & CLOSE HELPER ---
async def handle_close(channel, closer):
    topicData = channel.topic.split(' | ') if channel.topic else []
    logId = topicData[0] if len(topicData) > 0 else None
    openerId = topicData[1] if len(topicData) > 1 else None

    transcript = await chat_exporter.export(channel)
    if transcript is None:
        return
    
    opener = None
    if openerId:
        try:
            opener = await channel.guild.fetch_member(int(openerId))
        except:
            opener = None

    info = f"**Opened By:** {opener.mention if opener else 'Unknown'}\n**Closed By:** {closer.mention}\n📄 **Transcript:**"

    if logId:
        logChannel = channel.guild.get_channel(int(logId))
        if logChannel:
            f1 = discord.File(io.BytesIO(transcript.encode()), filename=f"{channel.name}-transcript.html")
            await logChannel.send(content=info, file=f1)

    if opener:
        try:
            f2 = discord.File(io.BytesIO(transcript.encode()), filename=f"{channel.name}-transcript.html")
            await opener.send(content=f"Your ticket **{channel.name}** has been closed.\n{info}", file=f2)
        except:
            pass

    await asyncio.sleep(5)
    try:
        await channel.delete()
    except:
        pass

# --- TICKET COMMAND GROUP ---
ticket_group = app_commands.Group(name="ticket", description="Ticket system commands", default_permissions=discord.Permissions(manage_guild=True))

@ticket_group.command(name="setup", description="Setup the ticket system")
async def setup(interaction: discord.Interaction, transcriptchannel: discord.TextChannel, staffteam: discord.Role, button1: str, icon1: str, button2: str = None, icon2: str = None, button3: str = None, icon3: str = None, button4: str = None, icon4: str = None):
    buttonsConfig = []
    inputs = [(button1, icon1), (button2, icon2), (button3, icon3), (button4, icon4)]
    for label, emoji in inputs:
        if label:
            buttonsConfig.append({"label": label, "emoji": emoji, "customId": f"ticket_{label}_{staffteam.id}_{transcriptchannel.id}"})

    await interaction.response.send_message("Send the **EMBED JSON** from https://discohook.org")
    def check(m): return m.author.id == interaction.user.id and m.channel.id == interaction.channel.id
    try:
        m = await client.wait_for('message', check=check, timeout=600.0)
        jsonData = json.loads(m.content)
        view = discord.ui.View()
        for btn in buttonsConfig:
            view.add_item(discord.ui.Button(label=btn['label'], emoji=btn['emoji'], custom_id=btn['customId'], style=discord.ButtonStyle.primary))
        await interaction.channel.send(embed=discord.Embed.from_dict(jsonData['embeds'][0]), view=view)
        try: await m.delete()
        except: pass
        await interaction.edit_original_response(content="✅ Ticket system active!")
    except:
        await interaction.edit_original_response(content="❌ Setup failed.")

@ticket_group.command(name="close", description="Close ticket")
async def close(interaction: discord.Interaction):
    if not interaction.channel.category or interaction.channel.category.name != "Tickets":
        return await interaction.response.send_message("❌ Not a ticket channel!", ephemeral=True)
    await interaction.response.send_message("🔒 Closing in 5 seconds...")
    await handle_close(interaction.channel, interaction.user)

@ticket_group.command(name="claim", description="Claim ticket")
async def claim(interaction: discord.Interaction):
    if not interaction.channel.category or interaction.channel.category.name != "Tickets":
        return await interaction.response.send_message("❌ Not a ticket channel!", ephemeral=True)
    await interaction.response.send_message(embed=discord.Embed(description=f"✅ This Ticket is now Handled by {interaction.user.mention}", color=0x57F287))

# --- PREFIX TAG COMMAND GROUP ---
prefixtag_group = app_commands.Group(name="prefixtag", description="Manage role prefixes", default_permissions=discord.Permissions(manage_guild=True))

@prefixtag_group.command(name="add", description="Add a prefix (Result: Prefix Name)")
async def tag_add(interaction: discord.Interaction, prefix: str, role: discord.Role):
    data = {}
    if os.path.exists('tags.json'):
        try:
            with open('tags.json', 'r') as f:
                c = f.read().strip()
                data = json.loads(c) if c else {}
        except: data = {}
    
    guild_id = str(interaction.guild.id)
    if guild_id not in data: data[guild_id] = {}
    data[guild_id][str(role.id)] = prefix
    
    with open('tags.json', 'w') as f:
        json.dump(data, f, indent=4)
    
    await interaction.response.send_message(f"✅ Prefix `{prefix}` added for {role.mention}. Members will be named `{prefix} Name`.")

@prefixtag_group.command(name="list", description="List all prefixes")
async def tag_list(interaction: discord.Interaction):
    if not os.path.exists('tags.json'): return await interaction.response.send_message("No tags.")
    with open('tags.json', 'r') as f:
        try: 
            all_data = json.load(f)
            data = all_data.get(str(interaction.guild.id), {})
        except: data = {}
    
    if not data: return await interaction.response.send_message("No tags set for this server.")
    desc = "\n".join([f"<@&{rid}>: `{pre} Name`" for rid, pre in data.items()])
    await interaction.response.send_message(embed=discord.Embed(title="Nickname Prefix Tags", description=desc, color=0x3498db))

@prefixtag_group.command(name="del", description="Delete a prefix")
async def tag_del(interaction: discord.Interaction, role: discord.Role):
    if not os.path.exists('tags.json'): return await interaction.response.send_message("No tags.")
    with open('tags.json', 'r') as f:
        try: data = json.load(f)
        except: data = {}

    guild_id = str(interaction.guild.id)
    if guild_id in data and str(role.id) in data[guild_id]:
        del data[guild_id][str(role.id)]
        with open('tags.json', 'w') as f:
            json.dump(data, f, indent=4)
        await interaction.response.send_message(f"✅ Deleted prefix for {role.name}")
    else:
        await interaction.response.send_message("❌ Role not found in tags.")

# --- STANDALONE UTILITY & MODERATION ---
@client.tree.command(name="help", description="List all available commands")
async def help(interaction: discord.Interaction):
    embed = discord.Embed(title="Bot Help Menu", color=0x3498db)
    embed.add_field(name="Ticket Commands", value="`/ticket setup`, `/ticket close`, `/ticket claim`, `/closerequest`", inline=False)
    embed.add_field(name="Tag Commands", value="`/prefixtag add`, `/prefixtag list`, `/prefixtag del`", inline=False)
    embed.add_field(name="Moderation", value="`/kick`, `/ban`, `/timeout`, `/lock`, `/unlock`", inline=False)
    embed.add_field(name="Support", value="[Support Server](https://discord.gg/dwBumb8bWf)", inline=False)
    await interaction.response.send_message(embed=embed)

@client.tree.command(name="kick")
@app_commands.checks.has_permissions(kick_members=True)
async def kick(interaction: discord.Interaction, member: discord.Member, reason: str = "No reason"):
    await member.kick(reason=reason)
    await interaction.response.send_message(f"✅ Kicked {member.name}")

@client.tree.command(name="ban")
@app_commands.checks.has_permissions(ban_members=True)
async def ban(interaction: discord.Interaction, member: discord.Member, reason: str = "No reason"):
    await member.ban(reason=reason)
    await interaction.response.send_message(f"✅ Banned {member.name}")

@client.tree.command(name="timeout")
@app_commands.checks.has_permissions(moderate_members=True)
async def timeout(interaction: discord.Interaction, member: discord.Member, minutes: int):
    await member.timeout(datetime.timedelta(minutes=minutes))
    await interaction.response.send_message(f"✅ Timed out {member.name} for {minutes}m")

@client.tree.command(name="lock")
@app_commands.checks.has_permissions(manage_channels=True)
async def lock(interaction: discord.Interaction):
    await interaction.channel.set_permissions(interaction.guild.default_role, send_messages=False)
    await interaction.response.send_message("🔒 Locked.")

@client.tree.command(name="unlock")
@app_commands.checks.has_permissions(manage_channels=True)
async def unlock(interaction: discord.Interaction):
    await interaction.channel.set_permissions(interaction.guild.default_role, send_messages=True)
    await interaction.response.send_message("🔓 Unlocked.")

@client.tree.command(name="closerequest", description="Request user to close ticket")
@app_commands.default_permissions(manage_guild=True)
async def closerequest(interaction: discord.Interaction):
    if not interaction.channel.category or interaction.channel.category.name != "Tickets":
        return await interaction.response.send_message("❌ Not a ticket channel!", ephemeral=True)
    view = discord.ui.View()
    view.add_item(discord.ui.Button(label="Accept & Close", emoji="✅", style=discord.ButtonStyle.success, custom_id="confirm_close"))
    view.add_item(discord.ui.Button(label="Deny & Keep Open", emoji="❌", style=discord.ButtonStyle.secondary, custom_id="deny_close"))
    await interaction.response.send_message(embed=discord.Embed(description=f"{interaction.user.mention} is requesting to close this ticket.", color=0xFEE75C), view=view)

# --- GLOBAL INTERACTION LISTENER ---
@client.event
async def on_interaction(interaction: discord.Interaction):
    if interaction.type == discord.InteractionType.component:
        custom_id = interaction.data.get('custom_id')

        if custom_id.startswith('ticket_'):
            parts = custom_id.split('_')
            if len(parts) < 4: return 
            categoryName, staffId, logId = parts[1], parts[2], parts[3]
            guild = interaction.guild
            category = discord.utils.get(guild.categories, name="Tickets") or await guild.create_category("Tickets")
            overwrites = {
                guild.default_role: discord.PermissionOverwrite(view_channel=False),
                interaction.user: discord.PermissionOverwrite(view_channel=True, send_messages=True),
                guild.get_role(int(staffId)): discord.PermissionOverwrite(view_channel=True, send_messages=True)
            }
            channel = await guild.create_text_channel(name=f"{categoryName}-{interaction.user.name}", category=category, topic=f"{logId} | {interaction.user.id}", overwrites=overwrites)
            view = discord.ui.View()
            view.add_item(discord.ui.Button(label="Close", emoji="🔒", style=discord.ButtonStyle.danger, custom_id="close_ticket"))
            view.add_item(discord.ui.Button(label="Claim", emoji="🙋‍♂️", style=discord.ButtonStyle.success, custom_id="claim_ticket"))
            await channel.send(content=f"{interaction.user.mention} | <@&{staffId}>", embed=discord.Embed(description=f"### {interaction.user.mention} opened a ticket under **__{categoryName}__** Category.\n \nPlease describe your issue and wait untill a Staff Member Responds.", color=0x57F287), view=view)
            await interaction.response.send_message(content=f"Ticket created: {channel.mention}", ephemeral=True)

        elif custom_id in ['close_ticket', 'confirm_close']:
            await interaction.response.send_message("🔒 Closing in 5 seconds...")
            await handle_close(interaction.channel, interaction.user)
        elif custom_id == 'claim_ticket':
            if not interaction.user.guild_permissions.manage_guild: return await interaction.response.send_message("❌ Staff only!", ephemeral=True)
            await interaction.response.send_message(embed=discord.Embed(description=f"✅ This Ticket is now Handled by {interaction.user.mention}", color=0x57F287))
        elif custom_id == 'deny_close':
            try: await interaction.message.delete()
            except: pass
            await interaction.response.send_message("Ticket remains open.", ephemeral=True)

@client.event
async def on_ready():
    await client.change_presence(activity=discord.Activity(type=discord.ActivityType.watching, name="Watching over Support"))
    print(f'✅ Bot is Online as {client.user}!')

client.run(os.getenv('TOKEN'))
