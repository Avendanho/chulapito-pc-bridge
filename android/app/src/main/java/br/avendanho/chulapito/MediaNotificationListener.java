package br.avendanho.chulapito;

import android.service.notification.NotificationListenerService;

/**
 * Serviço exigido pelo Android para ler sessões de mídia ativas.
 * O app não lê, guarda nem envia conteúdo de notificações.
 */
public final class MediaNotificationListener extends NotificationListenerService {
}
