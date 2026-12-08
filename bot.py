import os
import asyncio
import discord
from discord.ext import commands
from dotenv import load_dotenv

load_dotenv()
TOKEN = os.getenv("DISCORD_TOKEN")

intents = discord.Intents.default()
intents.message_content = True
intents.guilds = True

bot = commands.Bot(command_prefix="?", intents=intents)

# ---------- LỆNH ?help ----------
@bot.command(name="help")
async def help_command(ctx):
    embed = discord.Embed(
        title="📋 Danh sách lệnh",
        description="Bot quản lý ticket",
        color=discord.Color.blue()
    )
    embed.add_field(
        name="?help",
        value="Hiển thị menu trợ giúp này.",
        inline=False
    )
    embed.add_field(
        name="?close",
        value="Xóa kênh ticket hiện tại (chỉ trong kênh có tên bắt đầu bằng `ticket`).",
        inline=False
    )
    embed.add_field(
        name="?close_all",
        value="Xóa **tất cả** kênh ticket trong server (chỉ Admin).",
        inline=False
    )
    embed.add_field(
        name="?close_amount <số>",
        value="Xóa số lượng kênh ticket chỉ định (chỉ Admin). Ví dụ: `?close_amount 5`",
        inline=False
    )
    embed.set_footer(text="Ticket Bot • Yêu cầu quyền Administrator cho lệnh xóa hàng loạt")
    await ctx.send(embed=embed)

# ---------- ?close : XÓA KÊNH HIỆN TẠI ----------
@bot.command(name="close")
async def close(ctx):
    current_channel = ctx.channel
    # Chỉ xóa nếu tên kênh bắt đầu bằng "ticket"
    if current_channel.name.startswith("ticket"):
        await ctx.send("🗑️ Đang xóa kênh ticket này...")
        await asyncio.sleep(3)
        await current_channel.delete(reason=f"Ticket closed by {ctx.author}")
    else:
        await ctx.send("❌ Lệnh này chỉ được dùng trong kênh có tên bắt đầu bằng `ticket`.")

# ---------- ?close_all : XÓA TẤT CẢ KÊNH TICKET ----------
@bot.command(name="close_all")
@commands.has_permissions(administrator=True)
async def close_all(ctx):
    ticket_channels = [
        ch for ch in ctx.guild.channels
        if ch.name.startswith("ticket") and isinstance(ch, discord.TextChannel)
    ]
    if not ticket_channels:
        await ctx.send("ℹ️ Không tìm thấy kênh ticket nào để xóa.")
        return

    await ctx.send(f"🗑️ Đang xóa **{len(ticket_channels)}** kênh ticket...")
    deleted = 0
    for ch in ticket_channels:
        try:
            await ch.delete(reason=f"Bulk close by {ctx.author}")
            deleted += 1
            await asyncio.sleep(1)  # tránh rate limit
        except Exception as e:
            print(f"Lỗi khi xóa {ch.name}: {e}")
    await ctx.send(f"✅ Đã xóa thành công **{deleted}/{len(ticket_channels)}** kênh ticket.")

@close_all.error
async def close_all_error(ctx, error):
    if isinstance(error, commands.MissingPermissions):
        await ctx.send("❌ Bạn cần quyền **Administrator** để dùng lệnh này.")

# ---------- ?close_amount : XÓA SỐ LƯỢNG KÊNH TICKET ----------
@bot.command(name="close_amount")
@commands.has_permissions(administrator=True)
async def close_amount(ctx, amount: int):
    if amount <= 0:
        await ctx.send("❌ Số lượng phải là số nguyên dương.")
        return

    ticket_channels = [
        ch for ch in ctx.guild.channels
        if ch.name.startswith("ticket") and isinstance(ch, discord.TextChannel)
    ]

    if not ticket_channels:
        await ctx.send("ℹ️ Không tìm thấy kênh ticket nào.")
        return

    to_delete = ticket_channels[:amount]  # lấy đúng số lượng yêu cầu
    await ctx.send(f"🗑️ Đang xóa **{len(to_delete)}** kênh ticket...")

    deleted = 0
    for ch in to_delete:
        try:
            await ch.delete(reason=f"Bulk close by {ctx.author}")
            deleted += 1
            await asyncio.sleep(1)
        except Exception as e:
            print(f"Lỗi khi xóa {ch.name}: {e}")

    await ctx.send(f"✅ Đã xóa **{deleted}/{len(to_delete)}** kênh ticket.")

@close_amount.error
async def close_amount_error(ctx, error):
    if isinstance(error, commands.MissingPermissions):
        await ctx.send("❌ Bạn cần quyền **Administrator** để dùng lệnh này.")
    elif isinstance(error, commands.BadArgument):
        await ctx.send("❌ Vui lòng nhập một số nguyên. Ví dụ: `?close_amount 5`")

# ---------- KHỞI CHẠY ----------
@bot.event
async def on_ready():
    print(f"✅ Bot đã online: {bot.user}")
    await bot.change_presence(activity=discord.Game(name="?help để xem lệnh"))

if __name__ == "__main__":
    bot.run(TOKEN)
