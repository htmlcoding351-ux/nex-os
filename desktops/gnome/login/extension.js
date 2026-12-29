// Places the login box on the left and the logo in the corner, as on the login
// screen of the other NEX OS desktops. Signing in itself is not touched.
import {Extension, InjectionManager} from 'resource:///org/gnome/shell/extensions/extension.js';
import {LoginDialog} from 'resource:///org/gnome/shell/gdm/loginDialog.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const NARROW = 1000;

function move(box, x) {
    const width = box.x2 - box.x1;
    box.x1 = Math.floor(x);
    box.x2 = box.x1 + width;
    return box;
}

export default class NexLogin extends Extension {
    enable() {
        this._injections = new InjectionManager();
        const wide = area => area.x2 - area.x1 >= NARROW;
        this._injections.overrideMethod(LoginDialog.prototype, '_getCenterActorAllocation', original =>
            function (area, actor) {
                const box = original.call(this, area, actor);
                return wide(area) ? move(box, area.x1 + (area.x2 - area.x1) * 0.065) : box;
            });
        this._injections.overrideMethod(LoginDialog.prototype, '_getLogoBinAllocation', original =>
            function (area) {
                const box = original.call(this, area);
                return wide(area) ? move(box, area.x1 + 24) : box;
            });
        Main.layoutManager.uiGroup.queue_relayout();
    }

    disable() {
        this._injections.clear();
        this._injections = null;
    }
}
