<?php
// This file is part of Moodle - https://moodle.org/
// SPDX-License-Identifier: GPL-3.0-or-later

namespace block_good\privacy;

use core_privacy\local\metadata\collection;

/**
 * Privacy provider.
 *
 * @package    block_good
 * @copyright  2026 Example Author
 * @license    https://www.gnu.org/copyleft/gpl.html GNU GPL v3 or later
 */
class provider implements \core_privacy\local\metadata\provider {
    /**
     * Describe the stored personal data.
     *
     * @param collection $collection
     * @return collection
     */
    public static function get_metadata(collection $collection): collection {
        $collection->add_database_table('block_good_items', [
            'userid' => 'privacy:metadata:block_good_items:userid',
            'courseid' => 'privacy:metadata:block_good_items:courseid',
            'timecreated' => 'privacy:metadata:block_good_items:timecreated',
        ], 'privacy:metadata:block_good_items');
        return $collection;
    }
}
