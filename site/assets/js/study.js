/* تایمر و برنامه‌ریز هدف؛ بدون وابستگی و بدون درخواست به سرور */
(function () {
    'use strict';
    var page = document.currentScript.getAttribute('data-page');
    var $ = function (id) { return document.getElementById(id); };
    var send = $('send');

    function setStart(param) {
        if (!send) { return; }
        if (param) {
            send.href = 'tg://resolve?domain=' + encodeURIComponent(send.getAttribute('data-bot')) + '&start=' + param;
            $('command').textContent = '/start ' + param;
        } else {
            send.removeAttribute('href');
            $('command').textContent = '—';
        }
    }

    function num(id, max) {
        var v = parseFloat($(id).value);
        return isFinite(v) && v > 0 ? Math.min(v, max) : 0;
    }

    function load() {
        try { return JSON.parse(localStorage.getItem('studyTimer')) || {}; } catch (e) { return {}; }
    }

    if (page === 'timer') {
        var state = load();
        state = { total: state.total || 0, since: state.since || 0 };
        var save = function () {
            try { localStorage.setItem('studyTimer', JSON.stringify(state)); } catch (e) { /* حالت خصوصی */ }
        };
        var elapsed = function () { return state.total + (state.since ? Date.now() - state.since : 0); };
        var update = function () {
            var m = Math.min(960, Math.floor(num('minutes', 960)));
            setStart(m ? 'st_' + m : '');
        };
        var draw = function () {
            var s = Math.floor(elapsed() / 1000);
            $('clock').textContent = [s / 3600, (s % 3600) / 60, s % 60].map(function (n) {
                return String(Math.floor(n)).padStart(2, '0');
            }).join(':');
            $('toggle').textContent = state.since ? 'توقف' : (state.total ? 'ادامه' : 'شروع');
        };
        var fill = function () {
            var m = Math.min(960, Math.floor(elapsed() / 60000));
            $('minutes').value = m || '';
            update();
        };
        $('toggle').addEventListener('click', function () {
            if (state.since) { state.total = elapsed(); state.since = 0; fill(); } else { state.since = Date.now(); }
            save(); draw();
        });
        $('reset').addEventListener('click', function () {
            if (elapsed() > 60000 && !window.confirm('زمان تایمر پاک شود؟')) { return; }
            state = { total: 0, since: 0 };
            save(); draw(); fill();
        });
        $('minutes').addEventListener('input', update);
        setInterval(draw, 1000);
        draw(); fill();
    }

    if (page === 'goal') {
        var calc = function () {
            var days = (num('w', 7) || 1) * 30 / 7;
            var h = Math.min(600, Math.round(num('h', 18) * days));
            var t = Math.round(num('t', 1000) * days);
            var p = Math.round(num('p', 1000) * days);
            $('summary').textContent = 'هدف ماه: ' + h.toLocaleString('fa-IR') + ' ساعت، ' +
                t.toLocaleString('fa-IR') + ' تست، ' + p.toLocaleString('fa-IR') + ' صفحه';
            setStart(h || t || p ? 'goal_' + h + '_' + t + '_' + p : '');
        };
        ['h', 't', 'p', 'w'].forEach(function (id) { $(id).addEventListener('input', calc); });
        calc();
    }
}());
