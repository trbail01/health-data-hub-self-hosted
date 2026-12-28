"""Optional, user-activated Spotify soundtrack."""

SOUNDTRACK_HTML = """
<style>
.running-soundtrack {
    margin: 14px 0;
    padding: 12px 18px;
    border: 1px solid rgba(150,150,150,.25);
    border-radius: 16px;
    color: inherit;
}
.running-soundtrack summary {
    cursor: pointer;
    font-size: .85rem;
    font-weight: 600;
}
.running-soundtrack iframe {
    display: block;
    width: 100%;
    border: 0;
    border-radius: 12px;
    margin-top: 12px;
}
.running-soundtrack p {
    font-size: .75rem;
    opacity: .8;
    margin: 10px 0 0;
}
.running-soundtrack a {
    color: inherit;
}
@media print {
    .running-soundtrack { display: none; }
}
</style>

<details class="running-soundtrack" id="running-soundtrack">
    <summary>&#9835; Running Stats Soundtrack
        &mdash; Run, OneRepublic</summary>
    <div id="soundtrack-player"></div>
    <p><a href="https://open.spotify.com/track/2UbVnbE5FH6008mAm6Mmgw"
        target="_blank" rel="noopener noreferrer">
        Open in Spotify</a></p>
</details>

<script>
(() => {
    const panel = document.getElementById("running-soundtrack");
    const player = document.getElementById("soundtrack-player");
    panel.addEventListener("toggle", () => {
        if (!panel.open) {
            player.replaceChildren();
            return;
        }
        if (player.firstChild) return;
        const frame = document.createElement("iframe");
        frame.title = "Run by OneRepublic on Spotify";
        frame.referrerPolicy = "no-referrer";
        frame.height = "152";
        frame.allow = "autoplay; encrypted-media";
        frame.src = "https://open.spotify.com/embed/track/2UbVnbE5FH6008mAm6Mmgw";
        player.appendChild(frame);
    });
})();
</script>
"""
