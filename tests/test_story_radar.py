from scripts.publicar_story_radar import url_permitida


def test_story_so_aceita_release_do_modelo():
    assert url_permitida("https://github.com/pabloramoa-dev/previsao-modelo/releases/download/radar-1/REEL.mp4")
    assert not url_permitida("https://exemplo.com/REEL.mp4")
    assert not url_permitida("https://github.com/pabloramoa-dev/previsao-modelo/releases/download/x/REEL.mp4?a=1")
