import tomllib

from scripts.deploy.node_web_tunnel import NODE, PORTS, PYTHON, tunnel_configs


def test_each_stcp_candidate_has_a_matching_loopback_only_visitor():
    token = 'token-with-"quotes"'
    keys = ('primary-secret', 'standby-secret')
    mf_text, yun_text = tunnel_configs('frps.example', 7000, token, keys)
    mf = tomllib.loads(mf_text)
    yun = tomllib.loads(yun_text)
    assert mf['serverAddr'] == 'frps.example'
    assert yun['serverAddr'] == '127.0.0.1'
    for config in (mf, yun):
        assert config['serverPort'] == 7000
        assert config['auth'] == {'method': 'token', 'token': token}
        assert config['loginFailExit'] is False

    for port, key, proxy, visitor in zip(PORTS, keys, mf['proxies'], yun['visitors'], strict=True):
        assert proxy['type'] == visitor['type'] == 'stcp'
        assert proxy['name'] == visitor['serverName']
        assert proxy['secretKey'] == visitor['secretKey'] == key
        assert proxy['localIP'] == visitor['bindAddr'] == '127.0.0.1'
        assert proxy['localPort'] == visitor['bindPort'] == port
        assert 'remotePort' not in proxy


def test_python_origin_restores_the_existing_nginx_upstream_independently():
    mf, yun = map(tomllib.loads, tunnel_configs('frps.example', 7000, 'token', ('key',), PYTHON))
    proxy, = mf['proxies']
    visitor, = yun['visitors']
    assert proxy['localPort'] == visitor['bindPort'] == 8000
    assert proxy['localIP'] == visitor['bindAddr'] == '127.0.0.1'
    assert proxy['type'] == visitor['type'] == 'stcp' and 'remotePort' not in proxy
    assert proxy['name'] == visitor['serverName']
    assert PYTHON.unit != NODE.unit and PYTHON.task != NODE.task and PYTHON.directory != NODE.directory
