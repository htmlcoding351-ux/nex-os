package os.nex.studio;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.KeyStore;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/** Stream keys, encrypted with a key that never leaves the Android Keystore. */
class Keys {
    private static final String STORE = "AndroidKeyStore", NAME = "stream-keys", WAY = "AES/GCM/NoPadding";

    private static SharedPreferences file(Context c) {
        return c.getSharedPreferences("keys", Context.MODE_PRIVATE);
    }

    static boolean has(Context c, String service) {
        return file(c).contains(service);
    }

    static void forget(Context c, String service) {
        file(c).edit().remove(service).apply();
    }

    static void put(Context c, String service, String key) throws GeneralSecurityException, java.io.IOException {
        KeyStore k = KeyStore.getInstance(STORE);
        k.load(null);
        if (!k.containsAlias(NAME)) {
            KeyGenerator g = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, STORE);
            g.init(new KeyGenParameterSpec.Builder(NAME, KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                    .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build());
            g.generateKey();
        }
        Cipher e = Cipher.getInstance(WAY);
        e.init(Cipher.ENCRYPT_MODE, (SecretKey) k.getKey(NAME, null));
        file(c).edit().putString(service, Base64.encodeToString(e.getIV(), Base64.NO_WRAP) + ":" + Base64.encodeToString(e.doFinal(key.getBytes(StandardCharsets.UTF_8)), Base64.NO_WRAP)).apply();
    }

    static String get(Context c, String service) throws GeneralSecurityException, java.io.IOException {
        String[] v = file(c).getString(service, "").split(":");
        if (v.length != 2) return "";
        KeyStore k = KeyStore.getInstance(STORE);
        k.load(null);
        Cipher d = Cipher.getInstance(WAY);
        d.init(Cipher.DECRYPT_MODE, k.getKey(NAME, null), new GCMParameterSpec(128, Base64.decode(v[0], Base64.NO_WRAP)));
        return new String(d.doFinal(Base64.decode(v[1], Base64.NO_WRAP)), StandardCharsets.UTF_8);
    }
}
